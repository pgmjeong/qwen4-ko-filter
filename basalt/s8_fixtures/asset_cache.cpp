// asset_cache.cpp
//
// Thread-safe, byte-budgeted LRU cache for immutable runtime assets
// (textures, audio banks, shader blobs, ...). Assets are produced by a
// user-supplied loader, optionally on a background thread, and handed out
// through reference-counted handles. An asset that has at least one live
// handle is "pinned" and is never evicted.

#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <future>
#include <iterator>
#include <list>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace engine {
namespace assets {

using AssetId = std::string;
using Clock = std::chrono::steady_clock;

/// Immutable payload of a loaded asset.
struct AssetData {
    std::vector<std::uint8_t> bytes;
    std::string mimeType;
    Clock::time_point loadedAt{};
};

/// Snapshot of cache counters, returned by value from AssetCache::stats().
struct CacheStats {
    std::uint64_t hits = 0;
    std::uint64_t misses = 0;
    std::uint64_t loads = 0;
    std::uint64_t loadFailures = 0;
    std::uint64_t evictions = 0;
    std::uint64_t bytesEvicted = 0;
    std::size_t entryCount = 0;
    std::size_t pinnedCount = 0;
    std::size_t pendingLoads = 0;
    std::size_t usedBytes = 0;
    std::size_t budgetBytes = 0;
    double hitRatio = 0.0;
};

class AssetCache;

/**
 * @brief Reference-counted handle to a cached asset.
 *
 * While a handle is alive the referenced entry is pinned in the cache.
 * Handles are cheap to copy; each copy holds its own pin.
 */
class AssetHandle {
public:
    AssetHandle() = default;
    AssetHandle(AssetCache* owner, AssetId id,
                std::shared_ptr<const AssetData> data) noexcept;
    AssetHandle(const AssetHandle& other);
    AssetHandle(AssetHandle&& other) noexcept;
    AssetHandle& operator=(AssetHandle other) noexcept;
    ~AssetHandle();

    explicit operator bool() const noexcept { return data_ != nullptr; }
    const AssetData& operator*() const noexcept { return *data_; }
    const AssetData* operator->() const noexcept { return data_.get(); }
    const AssetId& id() const noexcept { return id_; }

    void reset() noexcept;
    friend void swap(AssetHandle& a, AssetHandle& b) noexcept {
        using std::swap;
        swap(a.owner_, b.owner_);
        swap(a.id_, b.id_);
        swap(a.data_, b.data_);
    }

private:
    AssetCache* owner_ = nullptr;
    AssetId id_;
    std::shared_ptr<const AssetData> data_;
};

class AssetCache {
public:
    using Loader = std::function<std::shared_ptr<AssetData>(const AssetId&)>;

    AssetCache(Loader loader, std::size_t budgetBytes);
    ~AssetCache();

    AssetCache(const AssetCache&) = delete;
    AssetCache& operator=(const AssetCache&) = delete;

    /// Returns a handle to the asset, loading it synchronously if needed.
    AssetHandle acquire(const AssetId& id);

    /// Starts background loads for assets that are neither cached nor pending.
    void prefetch(const std::vector<AssetId>& ids);

    /// Inserts an already-built asset, replacing any unpinned entry.
    AssetHandle put(const AssetId& id, std::shared_ptr<AssetData> data);

    /// Removes an entry if it is not pinned. Returns true if removed.
    bool invalidate(const AssetId& id);

    /// Drops all unpinned entries and abandons outstanding prefetches.
    void clear();

    void setBudget(std::size_t budgetBytes);
    bool contains(const AssetId& id) const;
    CacheStats stats() const;

private:
    friend class AssetHandle;

    struct Entry {
        std::shared_ptr<const AssetData> data;
        std::list<AssetId>::iterator lruPos;
        std::size_t bytes = 0;
        std::uint32_t pins = 0;
    };

    void retain(const AssetId& id);
    void release(const AssetId& id) noexcept;

    bool loadAndInsert(const AssetId& id);
    Entry& insertLocked(const AssetId& id, std::shared_ptr<const AssetData> data);
    void touchLocked(Entry& entry);
    void eraseLocked(std::unordered_map<AssetId, Entry>::iterator it);
    void evictLocked();
    void sweepPendingLocked();
    AssetHandle pinLocked(const AssetId& id, Entry& entry);

    Loader loader_;
    mutable std::mutex mutex_;
    std::list<AssetId> lru_;  // front = most recently used
    std::unordered_map<AssetId, Entry> entries_;
    std::unordered_map<AssetId, std::shared_future<bool>> pending_;
    std::size_t usedBytes_ = 0;
    std::size_t budgetBytes_;
    CacheStats stats_;
    std::atomic<bool> shuttingDown_{false};
};

// ---------------------------------------------------------------------------
// AssetHandle
// ---------------------------------------------------------------------------

AssetHandle::AssetHandle(AssetCache* owner, AssetId id,
                         std::shared_ptr<const AssetData> data) noexcept
    : owner_(owner), id_(std::move(id)), data_(std::move(data)) {}

AssetHandle::AssetHandle(const AssetHandle& other)
    : owner_(other.owner_), id_(other.id_), data_(other.data_) {
    if (owner_ != nullptr && data_ != nullptr) {
        owner_->retain(id_);
    }
}

AssetHandle::AssetHandle(AssetHandle&& other) noexcept
    : owner_(std::exchange(other.owner_, nullptr)),
      id_(std::move(other.id_)),
      data_(std::move(other.data_)) {}

AssetHandle& AssetHandle::operator=(AssetHandle other) noexcept {
    swap(*this, other);
    return *this;
}

AssetHandle::~AssetHandle() { reset(); }

void AssetHandle::reset() noexcept {
    if (owner_ != nullptr && data_ != nullptr) {
        owner_->release(id_);
    }
    owner_ = nullptr;
    data_.reset();
    id_.clear();
}

// ---------------------------------------------------------------------------
// AssetCache: construction / teardown
// ---------------------------------------------------------------------------

AssetCache::AssetCache(Loader loader, std::size_t budgetBytes)
    : loader_(std::move(loader)), budgetBytes_(budgetBytes) {
    if (!loader_) {
        throw std::invalid_argument("AssetCache requires a loader");
    }
}

AssetCache::~AssetCache() {
    shuttingDown_.store(true, std::memory_order_release);

    // Move outstanding loads out so we can wait for them without holding
    // the mutex; the load tasks need it to publish their results.
    std::unordered_map<AssetId, std::shared_future<bool>> outstanding;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        outstanding.swap(pending_);
    }
    for (auto& kv : outstanding) {
        if (kv.second.valid()) {
            kv.second.wait();
        }
    }
}

// ---------------------------------------------------------------------------
// AssetCache: pin bookkeeping
// ---------------------------------------------------------------------------

void AssetCache::retain(const AssetId& id) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = entries_.find(id);
    if (it != entries_.end()) {
        ++it->second.pins;
    }
}

void AssetCache::release(const AssetId& id) noexcept {
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = entries_.find(id);
    if (it == entries_.end() || it->second.pins == 0) {
        return;
    }
    if (--it->second.pins == 0 && usedBytes_ > budgetBytes_) {
        evictLocked();
    }
}

AssetHandle AssetCache::pinLocked(const AssetId& id, Entry& entry) {
    ++entry.pins;
    touchLocked(entry);
    return AssetHandle(this, id, entry.data);
}

// ---------------------------------------------------------------------------
// AssetCache: LRU maintenance
// ---------------------------------------------------------------------------

void AssetCache::touchLocked(Entry& entry) {
    if (entry.lruPos != lru_.begin()) {
        lru_.splice(lru_.begin(), lru_, entry.lruPos);
    }
}

void AssetCache::eraseLocked(std::unordered_map<AssetId, Entry>::iterator it) {
    usedBytes_ -= it->second.bytes;
    lru_.erase(it->second.lruPos);
    entries_.erase(it);
}

/**
 * @brief Evict least-recently-used, unpinned entries until the cache is
 *        within its byte budget or nothing evictable remains.
 *
 * Caller must hold mutex_.
 */
void AssetCache::evictLocked() {
    if (lru_.empty()) {
        return;
    }
    auto it = std::prev(lru_.end());
    while (usedBytes_ > budgetBytes_) {
        auto mapIt = entries_.find(*it);
        if (mapIt != entries_.end() && mapIt->second.pins == 0) {
            const std::size_t freed = mapIt->second.bytes;
            usedBytes_ -= freed;
            entries_.erase(mapIt);
            lru_.erase(it);
            ++stats_.evictions;
            stats_.bytesEvicted += freed;
        }
        if (it == lru_.begin()) {
            break;
        }
        --it;
    }
}

/**
 * @brief Insert or replace an entry and account for its size.
 *
 * Does not evict; callers decide when to enforce the budget.
 * Caller must hold mutex_.
 */
AssetCache::Entry& AssetCache::insertLocked(const AssetId& id,
                                            std::shared_ptr<const AssetData> data) {
    const std::size_t size = data ? data->bytes.size() : 0;

    auto [it, inserted] = entries_.try_emplace(id);
    Entry& entry = it->second;
    if (inserted) {
        lru_.push_front(id);
        entry.lruPos = lru_.begin();
    } else {
        usedBytes_ -= entry.bytes;
        touchLocked(entry);
    }
    entry.data = std::move(data);
    entry.bytes = size;
    usedBytes_ += size;
    return entry;
}

void AssetCache::sweepPendingLocked() {
    for (auto it = pending_.begin(); it != pending_.end();) {
        const bool done =
            it->second.wait_for(std::chrono::seconds(0)) == std::future_status::ready;
        it = done ? pending_.erase(it) : std::next(it);
    }
}

// ---------------------------------------------------------------------------
// AssetCache: loading
// ---------------------------------------------------------------------------

bool AssetCache::loadAndInsert(const AssetId& id) {
    if (shuttingDown_.load(std::memory_order_acquire)) {
        return false;
    }

    std::shared_ptr<AssetData> data;
    try {
        data = loader_(id);
    } catch (...) {
        data.reset();
    }

    std::lock_guard<std::mutex> lock(mutex_);
    if (!data) {
        ++stats_.loadFailures;
        return false;
    }
    data->loadedAt = Clock::now();
    insertLocked(id, std::move(data));
    ++stats_.loads;
    evictLocked();
    return true;
}

AssetHandle AssetCache::acquire(const AssetId& id) {
    constexpr int kMaxAttempts = 3;

    for (int attempt = 0; attempt < kMaxAttempts; ++attempt) {
        std::shared_future<bool> inflight;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            auto it = entries_.find(id);
            if (it != entries_.end()) {
                if (attempt == 0) {
                    ++stats_.hits;
                }
                return pinLocked(id, it->second);
            }
            if (attempt == 0) {
                ++stats_.misses;
            }

            auto pit = pending_.find(id);
            if (pit != pending_.end()) {
                inflight = pit->second;
            }
        }

        if (inflight.valid()) {
            // Someone else is already loading it; wait outside the lock.
            if (!inflight.get()) {
                return {};
            }
            continue;
        }

        // Load on the calling thread. Concurrent callers for the same id may
        // both reach this point; insertLocked() tolerates that.
        if (!loadAndInsert(id)) {
            return {};
        }
    }
    return {};
}

/**
 * @brief Kick off asynchronous loads for the given ids.
 *
 * Ids that are already cached or already being loaded are skipped.
 * Results are inserted unpinned and may be evicted before first use.
 */
void AssetCache::prefetch(const std::vector<AssetId>& ids) {
    if (shuttingDown_.load(std::memory_order_acquire)) {
        return;
    }
    std::lock_guard<std::mutex> lock(mutex_);
    sweepPendingLocked();
    for (const auto& id : ids) {
        if (entries_.count(id) != 0 || pending_.count(id) != 0) {
            continue;
        }
        auto fut = std::async(std::launch::async,
                              [this, id] { return loadAndInsert(id); });
        pending_.emplace(id, fut.share());
    }
}

AssetHandle AssetCache::put(const AssetId& id, std::shared_ptr<AssetData> data) {
    if (!data) {
        throw std::invalid_argument("AssetCache::put: null asset");
    }
    data->loadedAt = Clock::now();

    std::lock_guard<std::mutex> lock(mutex_);
    auto existing = entries_.find(id);
    if (existing != entries_.end() && existing->second.pins > 0) {
        // Never swap data out from under live handles; hand back the current one.
        return pinLocked(id, existing->second);
    }
    Entry& entry = insertLocked(id, std::move(data));
    evictLocked();
    return pinLocked(id, entry);
}

// ---------------------------------------------------------------------------
// AssetCache: maintenance and introspection
// ---------------------------------------------------------------------------

bool AssetCache::invalidate(const AssetId& id) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = entries_.find(id);
    if (it == entries_.end() || it->second.pins > 0) {
        return false;
    }
    eraseLocked(it);
    return true;
}

void AssetCache::clear() {
    std::lock_guard<std::mutex> lock(mutex_);
    pending_.clear();
    for (auto it = entries_.begin(); it != entries_.end();) {
        if (it->second.pins == 0) {
            auto victim = it++;
            eraseLocked(victim);
        } else {
            ++it;
        }
    }
}

void AssetCache::setBudget(std::size_t budgetBytes) {
    std::lock_guard<std::mutex> lock(mutex_);
    budgetBytes_ = budgetBytes;
    evictLocked();
}

bool AssetCache::contains(const AssetId& id) const {
    std::lock_guard<std::mutex> lock(mutex_);
    return entries_.find(id) != entries_.end();
}

CacheStats AssetCache::stats() const {
    std::unique_lock<std::mutex> lock(mutex_);
    CacheStats out;
    out.entryCount = entries_.size();
    out.pendingLoads = pending_.size();
    out.usedBytes = usedBytes_;
    out.budgetBytes = budgetBytes_;
    for (const auto& kv : entries_) {
        if (kv.second.pins > 0) {
            ++out.pinnedCount;
        }
    }
    lock.unlock();

    out.hits = stats_.hits;
    out.misses = stats_.misses;
    out.loads = stats_.loads;
    out.loadFailures = stats_.loadFailures;
    out.evictions = stats_.evictions;
    out.bytesEvicted = stats_.bytesEvicted;

    const std::uint64_t lookups = out.hits + out.misses;
    out.hitRatio = lookups == 0 ? 0.0
                                : static_cast<double>(out.hits) /
                                      static_cast<double>(lookups);
    return out;
}

}  // namespace assets
}  // namespace engine

#ifdef ASSET_CACHE_DEMO
#include <cstdio>
#include <thread>

int main() {
    using namespace engine::assets;

    AssetCache cache(
        [](const AssetId& id) {
            auto data = std::make_shared<AssetData>();
            data->bytes.assign(1024 + id.size() * 256, 0xAB);
            data->mimeType = "application/octet-stream";
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
            return data;
        },
        16 * 1024);

    cache.prefetch({"ui/atlas", "ui/font", "sfx/click", "sfx/hover"});

    std::vector<std::thread> workers;
    for (int t = 0; t < 4; ++t) {
        workers.emplace_back([&cache, t] {
            for (int i = 0; i < 200; ++i) {
                const AssetId id = "mesh/" + std::to_string((i * 7 + t) % 23);
                AssetHandle h = cache.acquire(id);
                if (h && h->bytes.empty()) {
                    std::fprintf(stderr, "empty asset %s\n", id.c_str());
                }
            }
        });
    }
    for (auto& w : workers) {
        w.join();
    }

    const CacheStats s = cache.stats();
    std::printf("entries=%zu used=%zu/%zu hits=%llu misses=%llu evictions=%llu "
                "ratio=%.3f\n",
                s.entryCount, s.usedBytes, s.budgetBytes,
                static_cast<unsigned long long>(s.hits),
                static_cast<unsigned long long>(s.misses),
                static_cast<unsigned long long>(s.evictions), s.hitRatio);
    return 0;
}
#endif
