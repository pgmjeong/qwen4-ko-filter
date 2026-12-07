using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Threading;
using System.Threading.Tasks;

namespace Basalt.Persistence
{
    /// <summary>
    /// Serializable snapshot of a single player save slot.
    /// </summary>
    public sealed class SaveData
    {
        public int FormatVersion { get; set; }
        public int SlotIndex { get; set; }
        public string PlayerName { get; set; }
        public int Level { get; set; }
        public long Experience { get; set; }
        public int Gold { get; set; }
        public string CurrentMapId { get; set; }
        public float PositionX { get; set; }
        public float PositionY { get; set; }
        public double PlayTimeSeconds { get; set; }
        public List<string> Inventory { get; set; } = new List<string>();
        public Dictionary<string, int> QuestProgress { get; set; } = new Dictionary<string, int>();
        public DateTime CreatedUtc { get; set; }
        public DateTime LastSavedUtc { get; set; }
        public string Checksum { get; set; }
    }

    /// <summary>
    /// Summary information shown on the load-game screen.
    /// </summary>
    public sealed class SaveSlotInfo
    {
        public int SlotIndex { get; set; }
        public bool Exists { get; set; }
        public bool IsCorrupt { get; set; }
        public string PlayerName { get; set; }
        public int Level { get; set; }
        public DateTime LastSavedUtc { get; set; }
        public TimeSpan PlayTime { get; set; }
    }

    public sealed class SaveCompletedEventArgs : EventArgs
    {
        public SaveCompletedEventArgs(int slot, bool success, Exception error)
        {
            Slot = slot;
            Success = success;
            Error = error;
        }

        public int Slot { get; }
        public bool Success { get; }
        public Exception Error { get; }
    }

    /// <summary>
    /// Reads and writes player save slots with checksum verification and rotating backups.
    /// </summary>
    public sealed class SaveDataManager : IDisposable
    {
        public const int CurrentFormatVersion = 3;
        public const int MaxSlots = 8;
        public const int MaxBackups = 3;

        private const string SaveFileExtension = ".sav";
        private const string BackupExtensionFormat = ".bak{0}";
        private const string TempExtension = ".tmp";

        private static readonly JsonSerializerOptions s_jsonOptions = new JsonSerializerOptions
        {
            WriteIndented = true,
            DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull
        };

        private readonly string _saveRoot;
        private readonly SemaphoreSlim _writeGate = new SemaphoreSlim(1, 1);
        private readonly Dictionary<int, SaveData> _cache = new Dictionary<int, SaveData>();
        private readonly object _cacheLock = new object();
        private bool _disposed;

        public event EventHandler<SaveCompletedEventArgs> SaveCompleted;

        public SaveDataManager()
            : this(Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "Basalt", "Saves"))
        {
        }

        public SaveDataManager(string saveRoot)
        {
            if (string.IsNullOrWhiteSpace(saveRoot))
            {
                throw new ArgumentException("Save root must be provided.", nameof(saveRoot));
            }

            _saveRoot = saveRoot;
            Directory.CreateDirectory(_saveRoot);
        }

        public string SaveRoot => _saveRoot;

        /// <summary>
        /// Returns the path of the primary save file for a slot.
        /// </summary>
        public string GetSlotPath(int slot)
        {
            ValidateSlot(slot);
            return Path.Combine(_saveRoot, "slot" + slot.ToString(CultureInfo.InvariantCulture) + SaveFileExtension);
        }

        private string GetBackupPath(int slot, int generation)
        {
            return GetSlotPath(slot) + string.Format(CultureInfo.InvariantCulture, BackupExtensionFormat, generation);
        }

        private static void ValidateSlot(int slot)
        {
            if (slot < 0 || slot >= MaxSlots)
            {
                throw new ArgumentOutOfRangeException(nameof(slot), slot, "Slot index is out of range.");
            }
        }

        /// <summary>
        /// Creates a fresh save for a new game in the given slot. Does not write it to disk.
        /// </summary>
        public SaveData CreateNew(int slot, string playerName)
        {
            ValidateSlot(slot);
            var data = new SaveData
            {
                FormatVersion = CurrentFormatVersion,
                SlotIndex = slot,
                PlayerName = string.IsNullOrWhiteSpace(playerName) ? "Player" : playerName.Trim(),
                Level = 1,
                Experience = 0,
                Gold = 50,
                CurrentMapId = "start_village",
                PositionX = 0f,
                PositionY = 0f,
                PlayTimeSeconds = 0,
                CreatedUtc = DateTime.UtcNow,
                LastSavedUtc = DateTime.UtcNow
            };

            lock (_cacheLock)
            {
                _cache[slot] = data;
            }

            return data;
        }

        /// <summary>
        /// Starts saving the slot in the background and raises <see cref="SaveCompleted"/> when done.
        /// </summary>
        public async void SaveSlotAsync(SaveData data)
        {
            if (data == null)
            {
                throw new ArgumentNullException(nameof(data));
            }

            ThrowIfDisposed();
            ValidateSlot(data.SlotIndex);

            await _writeGate.WaitAsync().ConfigureAwait(false);
            try
            {
                await WriteSlotCoreAsync(data).ConfigureAwait(false);

                lock (_cacheLock)
                {
                    _cache[data.SlotIndex] = data;
                }

                SaveCompleted?.Invoke(this, new SaveCompletedEventArgs(data.SlotIndex, true, null));
            }
            finally
            {
                _writeGate.Release();
            }
        }

        /// <summary>
        /// Saves the slot synchronously. Intended for shutdown paths where awaiting is not possible.
        /// </summary>
        public void SaveSlot(SaveData data)
        {
            if (data == null)
            {
                throw new ArgumentNullException(nameof(data));
            }

            ThrowIfDisposed();
            ValidateSlot(data.SlotIndex);

            _writeGate.Wait();
            try
            {
                WriteSlotCoreAsync(data).GetAwaiter().GetResult();
                lock (_cacheLock)
                {
                    _cache[data.SlotIndex] = data;
                }
            }
            finally
            {
                _writeGate.Release();
            }
        }

        private async Task WriteSlotCoreAsync(SaveData data)
        {
            string slotPath = GetSlotPath(data.SlotIndex);
            string tempPath = slotPath + TempExtension;

            data.FormatVersion = CurrentFormatVersion;
            data.Checksum = null;
            data.Checksum = ComputeChecksum(data);
            data.LastSavedUtc = DateTime.UtcNow;

            string json = JsonSerializer.Serialize(data, s_jsonOptions);
            byte[] bytes = Encoding.UTF8.GetBytes(json);

            using (var stream = new FileStream(tempPath, FileMode.Create, FileAccess.Write, FileShare.None,
                       4096, FileOptions.Asynchronous | FileOptions.WriteThrough))
            {
                await stream.WriteAsync(bytes, 0, bytes.Length).ConfigureAwait(false);
                await stream.FlushAsync().ConfigureAwait(false);
            }

            if (File.Exists(slotPath))
            {
                RotateBackups(data.SlotIndex);
                File.Copy(slotPath, GetBackupPath(data.SlotIndex, 1), true);
            }

            File.Copy(tempPath, slotPath, true);
            File.Delete(tempPath);
        }

        private void RotateBackups(int slot)
        {
            for (int generation = 1; generation < MaxBackups; generation++)
            {
                string source = GetBackupPath(slot, generation);
                string target = GetBackupPath(slot, generation + 1);

                if (File.Exists(source))
                {
                    File.Copy(source, target, true);
                }
            }
        }

        /// <summary>
        /// Loads a slot from disk. Falls back to the newest valid backup if the primary file is
        /// missing or fails checksum verification. Returns null if nothing usable exists.
        /// </summary>
        public SaveData LoadSlot(int slot)
        {
            ValidateSlot(slot);
            ThrowIfDisposed();

            lock (_cacheLock)
            {
                SaveData cached;
                if (_cache.TryGetValue(slot, out cached))
                {
                    return cached;
                }
            }

            SaveData loaded = TryLoadFile(GetSlotPath(slot));
            if (loaded == null)
            {
                for (int generation = 1; generation <= MaxBackups; generation++)
                {
                    loaded = TryLoadFile(GetBackupPath(slot, generation));
                    if (loaded != null)
                    {
                        Trace.WriteLine(string.Format(CultureInfo.InvariantCulture,
                            "Slot {0} restored from backup generation {1}.", slot, generation));
                        break;
                    }
                }
            }

            if (loaded != null)
            {
                loaded.SlotIndex = slot;
                lock (_cacheLock)
                {
                    _cache[slot] = loaded;
                }
            }

            return loaded;
        }

        private SaveData TryLoadFile(string path)
        {
            if (!File.Exists(path))
            {
                return null;
            }

            SaveData data;
            try
            {
                string json = File.ReadAllText(path, Encoding.UTF8);
                data = JsonSerializer.Deserialize<SaveData>(json, s_jsonOptions);
            }
            catch (JsonException ex)
            {
                Trace.WriteLine("Save file " + path + " is not valid JSON: " + ex.Message);
                return null;
            }
            catch (IOException ex)
            {
                Trace.WriteLine("Save file " + path + " could not be read: " + ex.Message);
                return null;
            }

            if (data == null)
            {
                return null;
            }

            if (data.FormatVersion > CurrentFormatVersion)
            {
                Trace.WriteLine("Save file " + path + " was written by a newer version of the game.");
                return null;
            }

            if (!VerifyChecksum(data))
            {
                Trace.WriteLine("Save file " + path + " failed checksum verification.");
                return null;
            }

            UpgradeFormat(data);
            return data;
        }

        private static void UpgradeFormat(SaveData data)
        {
            if (data.FormatVersion < 2)
            {
                if (data.Inventory == null)
                {
                    data.Inventory = new List<string>();
                }

                if (data.QuestProgress == null)
                {
                    data.QuestProgress = new Dictionary<string, int>();
                }
            }

            if (data.FormatVersion < 3)
            {
                if (data.CreatedUtc == default(DateTime))
                {
                    data.CreatedUtc = data.LastSavedUtc;
                }
            }

            data.FormatVersion = CurrentFormatVersion;
        }

        private static bool VerifyChecksum(SaveData data)
        {
            string stored = data.Checksum;
            if (string.IsNullOrEmpty(stored))
            {
                return false;
            }

            data.Checksum = null;
            string actual = ComputeChecksum(data);
            data.Checksum = stored;

            return string.Equals(stored, actual, StringComparison.OrdinalIgnoreCase);
        }

        private static string ComputeChecksum(SaveData data)
        {
            string payload = JsonSerializer.Serialize(data, s_jsonOptions);
            using (SHA256 sha = SHA256.Create())
            {
                byte[] hash = sha.ComputeHash(Encoding.UTF8.GetBytes(payload));
                var sb = new StringBuilder(hash.Length * 2);
                foreach (byte b in hash)
                {
                    sb.Append(b.ToString("x2", CultureInfo.InvariantCulture));
                }

                return sb.ToString();
            }
        }

        /// <summary>
        /// Builds summaries for every slot, for the load-game screen.
        /// </summary>
        public IList<SaveSlotInfo> GetSlotSummaries()
        {
            var result = new List<SaveSlotInfo>(MaxSlots);
            for (int slot = 0; slot < MaxSlots; slot++)
            {
                var info = new SaveSlotInfo { SlotIndex = slot };
                string path = GetSlotPath(slot);
                info.Exists = File.Exists(path);

                if (info.Exists)
                {
                    SaveData data = LoadSlot(slot);
                    if (data == null)
                    {
                        info.IsCorrupt = true;
                    }
                    else
                    {
                        info.PlayerName = data.PlayerName;
                        info.Level = data.Level;
                        info.LastSavedUtc = data.LastSavedUtc;
                        info.PlayTime = TimeSpan.FromSeconds(data.PlayTimeSeconds);
                    }
                }

                result.Add(info);
            }

            return result;
        }

        /// <summary>
        /// Deletes a slot and all of its backups.
        /// </summary>
        public void DeleteSlot(int slot)
        {
            ValidateSlot(slot);
            _writeGate.Wait();
            try
            {
                TryDelete(GetSlotPath(slot));
                TryDelete(GetSlotPath(slot) + TempExtension);
                for (int generation = 1; generation <= MaxBackups; generation++)
                {
                    TryDelete(GetBackupPath(slot, generation));
                }

                lock (_cacheLock)
                {
                    _cache.Remove(slot);
                }
            }
            finally
            {
                _writeGate.Release();
            }
        }

        private static void TryDelete(string path)
        {
            try
            {
                if (File.Exists(path))
                {
                    File.Delete(path);
                }
            }
            catch (IOException ex)
            {
                Trace.WriteLine("Could not delete " + path + ": " + ex.Message);
            }
        }

        public void InvalidateCache(int slot)
        {
            lock (_cacheLock)
            {
                _cache.Remove(slot);
            }
        }

        private void ThrowIfDisposed()
        {
            if (_disposed)
            {
                throw new ObjectDisposedException(nameof(SaveDataManager));
            }
        }

        public void Dispose()
        {
            if (_disposed)
            {
                return;
            }

            _disposed = true;
            _writeGate.Dispose();
        }
    }
}
