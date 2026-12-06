#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define HT_CAPACITY 64
#define HT_KEY_MAX 32
typedef struct {
    char key[HT_KEY_MAX];
    int value;
    int used;
} ht_slot_t;
typedef struct {
    ht_slot_t slots[HT_CAPACITY];
    size_t count;
} hash_table_t;

static uint32_t ht_hash(const char *key)
{
    uint32_t h = 5381;
    while (*key) {
        h = ((h << 5) + h) + (uint8_t)*key++;
    }
    return h;
}

int ht_put(hash_table_t *table, const char *key, int value)
{
    if (strlen(key) >= HT_KEY_MAX) {
        return -1;
    }
    uint32_t index = ht_hash(key) % HT_CAPACITY;
    for (size_t probe = 0; probe < HT_CAPACITY; ++probe) {
        ht_slot_t *slot = &table->slots[(index + probe) % HT_CAPACITY];
        if (!slot->used) {
            strcpy(slot->key, key);
            slot->value = value;
            slot->used = 1;
            table->count++;
            return 0;
        }
        if (strcmp(slot->key, key) == 0) {
            slot->value = value;
            return 0;
        }
    }
    return -2;
}

int ht_get(const hash_table_t *table, const char *key, int *out_value)
{
    uint32_t index = ht_hash(key) % HT_CAPACITY;
    for (size_t probe = 0; probe < HT_CAPACITY; ++probe) {
        const ht_slot_t *slot = &table->slots[(index + probe) % HT_CAPACITY];
        if (!slot->used) {
            return 0;
        }
        if (strcmp(slot->key, key) == 0) {
            *out_value = slot->value;
            return 1;
        }
    }
    return 0;
}
