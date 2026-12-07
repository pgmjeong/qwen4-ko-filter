using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;

namespace Basalt.World.Maps
{
    /// <summary>
    /// Lookup state for a single candidate map directory slot.
    /// </summary>
    public struct MapPathFlag
    {
        public bool Found;
        public string Dir;
        public int Priority;
    }

    /// <summary>
    /// Identifies the candidate locations that may contain map data.
    /// </summary>
    public enum MapPathSlot
    {
        Install = 0,
        UserData = 1,
        Mod = 2
    }

    /// <summary>
    /// A single entry from the map index file.
    /// </summary>
    public sealed class MapIndexEntry
    {
        public string Id { get; set; }
        public string FileName { get; set; }
        public int Width { get; set; }
        public int Height { get; set; }
        public int Version { get; set; }

        public override string ToString()
        {
            return string.Format(CultureInfo.InvariantCulture, "{0} ({1}x{2}, v{3})", Id, Width, Height, Version);
        }
    }

    public interface IMapLogger
    {
        void Info(string message);
        void Warn(string message);
        void Error(string message, Exception ex = null);
    }

    /// <summary>
    /// Resolves the directory that holds map data and loads the map index from it.
    /// Candidate locations are checked in priority order: mod directory, user data, install directory.
    /// </summary>
    public sealed class MapPathResolver
    {
        public const string MapFolderName = "maps";
        public const string IndexFileName = "map_index.txt";
        public const string ModConfigFileName = "mods.cfg";
        public const string ModDirKey = "map_mod_dir";

        private const int SlotCount = 3;
        private const int MinSupportedIndexVersion = 2;

        private static MapPathFlag[] g_map_path_flag = new MapPathFlag[SlotCount];
        private static readonly object s_flagLock = new object();

        private readonly IMapLogger _logger;
        private readonly string _installRoot;
        private readonly string _userDataRoot;
        private readonly Dictionary<string, MapIndexEntry> _indexCache =
            new Dictionary<string, MapIndexEntry>(StringComparer.OrdinalIgnoreCase);
        private readonly Dictionary<string, string> _resolvedFileCache =
            new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        private string _resolvedMapDir;
        private bool _indexLoaded;
        private int _indexVersion;

        public MapPathResolver(IMapLogger logger)
            : this(logger, AppContext.BaseDirectory,
                   Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Basalt"))
        {
        }

        public MapPathResolver(IMapLogger logger, string installRoot, string userDataRoot)
        {
            _logger = logger ?? throw new ArgumentNullException(nameof(logger));
            _installRoot = installRoot ?? string.Empty;
            _userDataRoot = userDataRoot ?? string.Empty;
        }

        public string ResolvedMapDirectory => _resolvedMapDir;

        public bool IsIndexLoaded => _indexLoaded;

        public int IndexVersion => _indexVersion;

        public IReadOnlyCollection<MapIndexEntry> Entries => _indexCache.Values;

        /// <summary>
        /// Probes every candidate location, picks the best one and loads its index file.
        /// Returns true if a usable map directory was found and its index was loaded.
        /// </summary>
        public bool Initialize()
        {
            var timer = Stopwatch.StartNew();
            ResetFlags();

            ProbeSlot(MapPathSlot.Install, Path.Combine(_installRoot, MapFolderName), 10);
            ProbeSlot(MapPathSlot.UserData, Path.Combine(_userDataRoot, MapFolderName), 20);

            string modDir = ReadModDirectoryFromConfig();
            if (!string.IsNullOrWhiteSpace(modDir))
            {
                ProbeSlot(MapPathSlot.Mod, modDir, 30);
            }

            string map_dir = SelectBestDirectory();
            if (map_dir != string.Empty)
            {
                string indexPath = Path.Combine(map_dir, IndexFileName);
                if (File.Exists(indexPath))
                {
                    _resolvedMapDir = map_dir;
                    _indexLoaded = LoadIndex(indexPath);
                }
                else
                {
                    _logger.Warn("Map directory '" + map_dir + "' has no index file.");
                    _indexLoaded = false;
                }
            }
            else
            {
                _logger.Error("No map directory could be resolved.");
                _indexLoaded = false;
            }

            timer.Stop();
            _logger.Info(string.Format(CultureInfo.InvariantCulture,
                "Map path resolution finished in {0} ms (dir={1}, entries={2}).",
                timer.ElapsedMilliseconds, _resolvedMapDir ?? "<none>", _indexCache.Count));

            return _indexLoaded;
        }

        /// <summary>
        /// Clears all slot state. Called at the start of every resolution pass.
        /// </summary>
        public static void ResetFlags()
        {
            lock (s_flagLock)
            {
                for (int i = 0; i < g_map_path_flag.Length; i++)
                {
                    g_map_path_flag[i] = new MapPathFlag
                    {
                        Found = false,
                        Dir = null,
                        Priority = 0
                    };
                }
            }
        }

        /// <summary>
        /// Returns a copy of the flag for the given slot.
        /// </summary>
        public static MapPathFlag GetFlag(MapPathSlot slot)
        {
            lock (s_flagLock)
            {
                return g_map_path_flag[(int)slot];
            }
        }

        public static bool IsSlotFound(MapPathSlot slot)
        {
            return GetFlag(slot).Found;
        }

        private void ProbeSlot(MapPathSlot slot, string candidate, int priority)
        {
            if (string.IsNullOrWhiteSpace(candidate))
            {
                _logger.Info("Slot " + slot + " has no candidate path.");
                return;
            }

            string normalized;
            try
            {
                normalized = Path.GetFullPath(candidate);
            }
            catch (Exception ex) when (ex is ArgumentException || ex is NotSupportedException || ex is PathTooLongException)
            {
                _logger.Warn("Slot " + slot + " candidate path is invalid: " + candidate + " (" + ex.Message + ")");
                return;
            }

            if (!Directory.Exists(normalized))
            {
                _logger.Info("Slot " + slot + " candidate does not exist: " + normalized);
                return;
            }

            if (!ContainsAnyMapFile(normalized))
            {
                _logger.Info("Slot " + slot + " candidate contains no map files: " + normalized);
                return;
            }

            MarkSlotFound(slot, normalized, priority);
            _logger.Info("Slot " + slot + " found map data at " + normalized + " (priority " + priority + ").");
        }

        private static void MarkSlotFound(MapPathSlot slot, string dir, int priority)
        {
            lock (s_flagLock)
            {
                MapPathFlag flag = g_map_path_flag[(int)slot];
                flag.Found = true;
                flag.Dir = dir;
                flag.Priority = priority;
            }
        }

        private string SelectBestDirectory()
        {
            string bestDir = null;
            int bestPriority = int.MinValue;

            lock (s_flagLock)
            {
                for (int i = 0; i < g_map_path_flag.Length - 1; i++)
                {
                    MapPathFlag flag = g_map_path_flag[i];
                    if (!flag.Found)
                    {
                        continue;
                    }

                    if (flag.Priority > bestPriority)
                    {
                        bestPriority = flag.Priority;
                        bestDir = flag.Dir;
                    }
                }
            }

            if (bestDir != null)
            {
                _logger.Info("Selected map directory " + bestDir + " with priority " + bestPriority + ".");
            }

            return bestDir;
        }

        private static bool ContainsAnyMapFile(string dir)
        {
            try
            {
                if (File.Exists(Path.Combine(dir, IndexFileName)))
                {
                    return true;
                }

                return Directory.EnumerateFiles(dir, "*.map", SearchOption.TopDirectoryOnly).Any();
            }
            catch (UnauthorizedAccessException)
            {
                return false;
            }
            catch (IOException)
            {
                return false;
            }
        }

        private string ReadModDirectoryFromConfig()
        {
            string configPath = Path.Combine(_userDataRoot, ModConfigFileName);
            if (!File.Exists(configPath))
            {
                return null;
            }

            try
            {
                foreach (string rawLine in File.ReadLines(configPath, Encoding.UTF8))
                {
                    string line = rawLine.Trim();
                    if (line.Length == 0 || line.StartsWith("#", StringComparison.Ordinal))
                    {
                        continue;
                    }

                    int eq = line.IndexOf('=');
                    if (eq <= 0)
                    {
                        continue;
                    }

                    string key = line.Substring(0, eq).Trim();
                    string value = line.Substring(eq + 1).Trim().Trim('"');

                    if (string.Equals(key, ModDirKey, StringComparison.OrdinalIgnoreCase))
                    {
                        if (value.Length == 0)
                        {
                            return null;
                        }

                        if (!Path.IsPathRooted(value))
                        {
                            value = Path.Combine(_userDataRoot, value);
                        }

                        return value;
                    }
                }
            }
            catch (IOException ex)
            {
                _logger.Warn("Could not read mod config: " + ex.Message);
            }

            return null;
        }

        private bool LoadIndex(string indexPath)
        {
            _indexCache.Clear();
            _resolvedFileCache.Clear();
            _indexVersion = 0;

            string[] lines;
            try
            {
                lines = File.ReadAllLines(indexPath, Encoding.UTF8);
            }
            catch (IOException ex)
            {
                _logger.Error("Failed to read map index " + indexPath, ex);
                return false;
            }
            catch (UnauthorizedAccessException ex)
            {
                _logger.Error("Access denied reading map index " + indexPath, ex);
                return false;
            }

            if (lines.Length == 0)
            {
                _logger.Warn("Map index " + indexPath + " is empty.");
                return false;
            }

            if (!TryParseHeader(lines[0], out _indexVersion))
            {
                _logger.Error("Map index " + indexPath + " has an invalid header: " + lines[0]);
                return false;
            }

            if (_indexVersion < MinSupportedIndexVersion)
            {
                _logger.Error(string.Format(CultureInfo.InvariantCulture,
                    "Map index version {0} is older than the minimum supported version {1}.",
                    _indexVersion, MinSupportedIndexVersion));
                return false;
            }

            int skipped = 0;
            for (int lineNo = 1; lineNo < lines.Length; lineNo++)
            {
                string line = lines[lineNo].Trim();
                if (line.Length == 0 || line[0] == '#')
                {
                    continue;
                }

                MapIndexEntry entry;
                if (!TryParseEntry(line, out entry))
                {
                    skipped++;
                    _logger.Warn(string.Format(CultureInfo.InvariantCulture,
                        "Skipping malformed index line {0}: {1}", lineNo + 1, line));
                    continue;
                }

                if (_indexCache.ContainsKey(entry.Id))
                {
                    skipped++;
                    _logger.Warn("Duplicate map id '" + entry.Id + "' in index; keeping the first entry.");
                    continue;
                }

                _indexCache.Add(entry.Id, entry);
            }

            _logger.Info(string.Format(CultureInfo.InvariantCulture,
                "Loaded {0} map entries from {1} ({2} skipped).", _indexCache.Count, indexPath, skipped));

            return _indexCache.Count > 0;
        }

        private static bool TryParseHeader(string line, out int version)
        {
            version = 0;
            if (string.IsNullOrEmpty(line))
            {
                return false;
            }

            const string prefix = "MAPINDEX";
            string trimmed = line.Trim();
            if (!trimmed.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            string rest = trimmed.Substring(prefix.Length).Trim();
            if (rest.StartsWith("v", StringComparison.OrdinalIgnoreCase))
            {
                rest = rest.Substring(1);
            }

            return int.TryParse(rest, NumberStyles.Integer, CultureInfo.InvariantCulture, out version);
        }

        private static bool TryParseEntry(string line, out MapIndexEntry entry)
        {
            entry = null;
            string[] parts = line.Split('|');
            if (parts.Length < 4)
            {
                return false;
            }

            string id = parts[0].Trim();
            string file = parts[1].Trim();
            if (id.Length == 0 || file.Length == 0)
            {
                return false;
            }

            if (file.IndexOfAny(Path.GetInvalidPathChars()) >= 0)
            {
                return false;
            }

            int width;
            int height;
            if (!int.TryParse(parts[2].Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out width) ||
                !int.TryParse(parts[3].Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out height))
            {
                return false;
            }

            if (width <= 0 || height <= 0)
            {
                return false;
            }

            int version = 1;
            if (parts.Length > 4)
            {
                int.TryParse(parts[4].Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out version);
            }

            entry = new MapIndexEntry
            {
                Id = id,
                FileName = file,
                Width = width,
                Height = height,
                Version = version
            };
            return true;
        }

        /// <summary>
        /// Looks up an index entry by its map id.
        /// </summary>
        public bool TryGetEntry(string mapId, out MapIndexEntry entry)
        {
            entry = null;
            if (!_indexLoaded || string.IsNullOrEmpty(mapId))
            {
                return false;
            }

            return _indexCache.TryGetValue(mapId, out entry);
        }

        /// <summary>
        /// Returns the absolute path of the data file for the given map id, or null if it cannot be found.
        /// Results are cached for the lifetime of the resolver.
        /// </summary>
        public string GetMapFilePath(string mapId)
        {
            if (string.IsNullOrEmpty(mapId))
            {
                return null;
            }

            string cached;
            if (_resolvedFileCache.TryGetValue(mapId, out cached))
            {
                return cached;
            }

            MapIndexEntry entry;
            if (!TryGetEntry(mapId, out entry))
            {
                _logger.Warn("Unknown map id requested: " + mapId);
                return null;
            }

            string path = FindFileAcrossSlots(entry.FileName);
            if (path == null)
            {
                _logger.Warn("Map file '" + entry.FileName + "' for id '" + mapId + "' was not found in any location.");
            }

            _resolvedFileCache[mapId] = path;
            return path;
        }

        private string FindFileAcrossSlots(string fileName)
        {
            if (!string.IsNullOrEmpty(_resolvedMapDir))
            {
                string primary = Path.Combine(_resolvedMapDir, fileName);
                if (File.Exists(primary))
                {
                    return primary;
                }
            }

            List<MapPathFlag> fallbacks = new List<MapPathFlag>();
            lock (s_flagLock)
            {
                foreach (MapPathFlag flag in g_map_path_flag)
                {
                    if (flag.Found && !string.IsNullOrEmpty(flag.Dir))
                    {
                        fallbacks.Add(flag);
                    }
                }
            }

            foreach (MapPathFlag flag in fallbacks.OrderByDescending(f => f.Priority))
            {
                if (string.Equals(flag.Dir, _resolvedMapDir, StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }

                string candidate = Path.Combine(flag.Dir, fileName);
                if (File.Exists(candidate))
                {
                    _logger.Info("Map file '" + fileName + "' resolved from fallback location " + flag.Dir + ".");
                    return candidate;
                }
            }

            return null;
        }

        /// <summary>
        /// Drops all cached lookups and re-runs the full resolution.
        /// </summary>
        public bool Reload()
        {
            _logger.Info("Reloading map paths.");
            _resolvedMapDir = null;
            _indexLoaded = false;
            _indexCache.Clear();
            _resolvedFileCache.Clear();
            return Initialize();
        }

        /// <summary>
        /// Builds a human-readable summary of the current slot state, for the debug console.
        /// </summary>
        public static string DescribeSlots()
        {
            var sb = new StringBuilder();
            lock (s_flagLock)
            {
                for (int i = 0; i < g_map_path_flag.Length; i++)
                {
                    MapPathFlag flag = g_map_path_flag[i];
                    sb.Append(((MapPathSlot)i).ToString().PadRight(10));
                    sb.Append(flag.Found ? " found    " : " missing  ");
                    sb.Append("prio=").Append(flag.Priority.ToString(CultureInfo.InvariantCulture).PadLeft(3));
                    sb.Append("  ");
                    sb.AppendLine(flag.Dir ?? "-");
                }
            }

            return sb.ToString();
        }

        /// <summary>
        /// Validates that every entry in the index has a matching data file on disk.
        /// Returns the ids of entries whose files are missing.
        /// </summary>
        public IList<string> ValidateIndex()
        {
            var missing = new List<string>();
            if (!_indexLoaded)
            {
                return missing;
            }

            foreach (MapIndexEntry entry in _indexCache.Values.OrderBy(e => e.Id, StringComparer.Ordinal))
            {
                if (GetMapFilePath(entry.Id) == null)
                {
                    missing.Add(entry.Id);
                }
            }

            if (missing.Count > 0)
            {
                _logger.Warn(string.Format(CultureInfo.InvariantCulture,
                    "{0} of {1} indexed maps are missing their data files.", missing.Count, _indexCache.Count));
            }

            return missing;
        }
    }
}
