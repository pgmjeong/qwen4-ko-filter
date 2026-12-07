/**
 * @file config_loader.c
 * @brief INI-style configuration loader.
 *
 * Supported syntax:
 *   - [section] headers (names are case-sensitive)
 *   - key = value pairs; whitespace around keys and values is trimmed
 *   - single- and double-quoted values; double quotes support \" \\ \n \t
 *   - ';' and '#' comments, full-line or trailing (outside quotes)
 *   - "@include <path>" directives, resolved relative to the including file
 *
 * Entries are kept in a flat, dynamically grown array. Lookups are linear,
 * which is fine for the configuration sizes this module is meant for.
 * A later definition of the same section/key pair overrides an earlier one.
 */

#include <ctype.h>
#include <errno.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CFG_MAX_LINE     4096
#define CFG_MAX_NAME     128
#define CFG_MAX_PATH     1024
#define CFG_MAX_INCLUDE  8
#define CFG_INITIAL_CAP  32
#define CFG_ERROR_LEN    256

typedef struct cfg_entry {
    char  section[CFG_MAX_NAME];
    char  key[CFG_MAX_NAME];
    char *value;
    int   line;
} cfg_entry;

typedef struct config {
    cfg_entry *entries;
    size_t     count;
    size_t     capacity;
    char       error[CFG_ERROR_LEN];
    int        error_line;
} config;

static void cfg_set_error(config *cfg, int line, const char *fmt, ...)
{
    va_list ap;

    va_start(ap, fmt);
    vsnprintf(cfg->error, sizeof(cfg->error), fmt, ap);
    va_end(ap);
    cfg->error_line = line;
}

static char *cfg_strdup(const char *s)
{
    size_t len = strlen(s);
    char *copy = malloc(len + 1);

    if (copy != NULL) {
        memcpy(copy, s, len + 1);
    }
    return copy;
}

static char *trim_left(char *s)
{
    while (*s != '\0' && isspace((unsigned char)*s)) {
        s++;
    }
    return s;
}

static void trim_right(char *s)
{
    char *end = s + strlen(s) - 1;

    while (isspace((unsigned char)*end) && end >= s) {
        *end-- = '\0';
    }
}

/**
 * @brief Trim leading and trailing whitespace in place.
 * @param s Mutable, NUL-terminated string.
 * @return Pointer to the first non-whitespace character inside @p s.
 */
static char *trim(char *s)
{
    char *start = trim_left(s);

    trim_right(start);
    return start;
}

/**
 * @brief Cut a trailing comment from a line, honouring quoted regions.
 *
 * A comment starts at ';' or '#' when it is either the first character of
 * the line or preceded by whitespace, and it is not inside quotes.
 */
static void strip_comment(char *s)
{
    char quote = '\0';
    char *p;

    for (p = s; *p != '\0'; p++) {
        if (quote != '\0') {
            if (*p == '\\' && quote == '"' && p[1] != '\0') {
                p++;
            } else if (*p == quote) {
                quote = '\0';
            }
            continue;
        }
        if (*p == '"' || *p == '\'') {
            quote = *p;
        } else if ((*p == ';' || *p == '#') &&
                   (p == s || isspace((unsigned char)p[-1]))) {
            *p = '\0';
            return;
        }
    }
}

/**
 * @brief Decode a quoted value into @p out.
 *
 * @param in      Input starting at the opening quote character.
 * @param out     Destination buffer.
 * @param outsz   Size of @p out in bytes.
 * @return 0 on success, -1 on unterminated quote, -2 if @p out is too small,
 *         -3 if non-whitespace text follows the closing quote.
 */
static int parse_quoted(const char *in, char *out, size_t outsz)
{
    const char quote = *in++;
    size_t n = 0;

    while (*in != '\0' && *in != quote) {
        char c = *in++;

        if (c == '\\' && quote == '"' && *in != '\0') {
            char esc = *in++;
            switch (esc) {
            case 'n':  c = '\n'; break;
            case 't':  c = '\t'; break;
            case 'r':  c = '\r'; break;
            default:   c = esc;  break;
            }
        }
        if (n + 1 >= outsz) {
            return -2;
        }
        out[n++] = c;
    }
    if (*in != quote) {
        return -1;
    }
    out[n] = '\0';

    for (in++; *in != '\0'; in++) {
        if (!isspace((unsigned char)*in)) {
            return -3;
        }
    }
    return 0;
}

static int ensure_capacity(config *cfg)
{
    size_t new_cap;

    if (cfg->count < cfg->capacity) {
        return 0;
    }
    new_cap = cfg->capacity ? cfg->capacity * 2 : CFG_INITIAL_CAP;
    cfg->entries = realloc(cfg->entries, new_cap * sizeof(*cfg->entries));
    if (cfg->entries == NULL) {
        cfg_set_error(cfg, 0, "out of memory growing entry table to %zu",
                      new_cap);
        return -1;
    }
    cfg->capacity = new_cap;
    return 0;
}

static cfg_entry *find_entry(const config *cfg, const char *section,
                             const char *key)
{
    size_t i;

    if (section == NULL) {
        section = "";
    }
    for (i = 0; i < cfg->count; i++) {
        cfg_entry *e = &cfg->entries[i];
        if (strcmp(e->section, section) == 0 && strcmp(e->key, key) == 0) {
            return e;
        }
    }
    return NULL;
}

static int cfg_put(config *cfg, const char *section, const char *key,
                   const char *value, int line)
{
    cfg_entry *e;
    char *copy;

    if (strlen(key) >= CFG_MAX_NAME) {
        cfg_set_error(cfg, line, "key name too long: '%.32s...'", key);
        return -1;
    }

    copy = cfg_strdup(value);
    if (copy == NULL) {
        cfg_set_error(cfg, line, "out of memory");
        return -1;
    }

    e = find_entry(cfg, section, key);
    if (e != NULL) {
        free(e->value);
        e->value = copy;
        e->line = line;
        return 0;
    }

    if (ensure_capacity(cfg) != 0) {
        free(copy);
        return -1;
    }

    e = &cfg->entries[cfg->count++];
    memset(e, 0, sizeof(*e));
    strncpy(e->section, section, CFG_MAX_NAME - 1);
    strncpy(e->key, key, CFG_MAX_NAME - 1);
    e->value = copy;
    e->line = line;
    return 0;
}

/**
 * @brief Build the path of an included file.
 *
 * Absolute include paths are used as-is; relative ones are resolved against
 * the directory of the including file.
 */
static int resolve_include_path(const char *base, const char *inc,
                                char *out, size_t outsz)
{
    const char *slash;
    int written;

    if (inc[0] == '/') {
        written = snprintf(out, outsz, "%s", inc);
    } else {
        slash = strrchr(base, '/');
        if (slash == NULL) {
            written = snprintf(out, outsz, "%s", inc);
        } else {
            written = snprintf(out, outsz, "%.*s/%s",
                               (int)(slash - base), base, inc);
        }
    }
    if (written < 0 || (size_t)written >= outsz) {
        return -1;
    }
    return 0;
}

static int parse_file(config *cfg, const char *path, int depth);
static int handle_include(config *cfg, const char *path, const char *arg,
                          int lineno, int depth)
{
    char target[CFG_MAX_PATH];
    char unquoted[CFG_MAX_PATH];
    const char *name = arg;

    if (*arg == '"' || *arg == '\'') {
        if (parse_quoted(arg, unquoted, sizeof(unquoted)) != 0) {
            cfg_set_error(cfg, lineno, "%s: malformed include path", path);
            return -1;
        }
        name = unquoted;
    }
    if (*name == '\0') {
        cfg_set_error(cfg, lineno, "%s: empty include path", path);
        return -1;
    }
    if (resolve_include_path(path, name, target, sizeof(target)) != 0) {
        cfg_set_error(cfg, lineno, "%s: include path too long", path);
        return -1;
    }
    return parse_file(cfg, target, depth + 1);
}

static int parse_section_header(config *cfg, const char *path, char *p,
                                int lineno, char *section, size_t secsz)
{
    char *close = strchr(p, ']');
    char *name;
    size_t len;

    if (close == NULL) {
        cfg_set_error(cfg, lineno, "%s: missing ']' in section header", path);
        return -1;
    }
    if (*trim_left(close + 1) != '\0') {
        cfg_set_error(cfg, lineno, "%s: trailing text after section header",
                      path);
        return -1;
    }
    *close = '\0';
    name = trim(p + 1);
    len = strlen(name);
    if (len == 0 || len >= secsz) {
        cfg_set_error(cfg, lineno, "%s: invalid section name length %zu",
                      path, len);
        return -1;
    }
    memcpy(section, name, len + 1);
    return 0;
}

static int parse_file(config *cfg, const char *path, int depth)
{
    char section[CFG_MAX_NAME] = "";
    char value_buf[CFG_MAX_LINE];
    char *line;
    FILE *fp;
    int lineno = 0;
    int rc = 0;

    fp = fopen(path, "r");
    if (fp == NULL) {
        cfg_set_error(cfg, 0, "%s: %s", path, strerror(errno));
        return -1;
    }
    line = malloc(CFG_MAX_LINE);
    if (line == NULL) {
        fclose(fp);
        cfg_set_error(cfg, 0, "out of memory");
        return -1;
    }

    while (fgets(line, CFG_MAX_LINE, fp) != NULL) {
        size_t raw_len = strlen(line);
        char *p, *eq, *key, *value;

        lineno++;
        if (raw_len == CFG_MAX_LINE - 1 && line[raw_len - 1] != '\n' &&
            !feof(fp)) {
            cfg_set_error(cfg, lineno, "%s: line too long", path);
            rc = -1;
            goto out;
        }
        line[strcspn(line, "\r\n")] = '\0';

        p = trim(line);
        if (*p == '\0' || *p == ';' || *p == '#') {
            continue;
        }

        if (strncmp(p, "@include", 8) == 0 &&
            (p[8] == '\0' || isspace((unsigned char)p[8]))) {
            if (depth + 1 > CFG_MAX_INCLUDE) {
                cfg_set_error(cfg, lineno,
                              "%s: include depth limit (%d) exceeded",
                              path, CFG_MAX_INCLUDE);
                return -1;
            }
            strip_comment(p + 8);
            if (handle_include(cfg, path, trim(p + 8), lineno, depth) != 0) {
                rc = -1;
                goto out;
            }
            continue;
        }

        strip_comment(p);
        p = trim(p);

        if (*p == '[') {
            if (parse_section_header(cfg, path, p, lineno, section,
                                     sizeof(section)) != 0) {
                rc = -1;
                goto out;
            }
            continue;
        }

        eq = strchr(p, '=');
        if (eq == NULL) {
            cfg_set_error(cfg, lineno, "%s: expected 'key = value'", path);
            rc = -1;
            goto out;
        }
        *eq = '\0';
        key = trim(p);
        value = trim(eq + 1);

        if (*key == '\0') {
            cfg_set_error(cfg, lineno, "%s: empty key", path);
            rc = -1;
            goto out;
        }

        if (*value == '"' || *value == '\'') {
            int qrc = parse_quoted(value, value_buf, sizeof(value_buf));
            if (qrc != 0) {
                cfg_set_error(cfg, lineno, "%s: bad quoted value for '%s' (%d)",
                              path, key, qrc);
                rc = -1;
                goto out;
            }
            value = value_buf;
        }

        if (cfg_put(cfg, section, key, value, lineno) != 0) {
            rc = -1;
            goto out;
        }
    }

    if (ferror(fp)) {
        cfg_set_error(cfg, lineno, "%s: read error", path);
        rc = -1;
    }

out:
    free(line);
    fclose(fp);
    return rc;
}

/**
 * @brief Allocate an empty configuration object.
 * @return New object, or NULL on allocation failure.
 */
config *config_create(void)
{
    return calloc(1, sizeof(config));
}

/**
 * @brief Parse @p path (and any files it includes) into @p cfg.
 *
 * Values loaded later override values with the same section/key already
 * present in @p cfg, so this can be called repeatedly to layer files.
 *
 * @return 0 on success, -1 on error (see config_last_error()).
 */
int config_load(config *cfg, const char *path)
{
    if (cfg == NULL || path == NULL) {
        return -1;
    }
    cfg->error[0] = '\0';
    cfg->error_line = 0;
    return parse_file(cfg, path, 0);
}

int config_set(config *cfg, const char *section, const char *key,
               const char *value)
{
    if (cfg == NULL || key == NULL || value == NULL) {
        return -1;
    }
    if (section == NULL) {
        section = "";
    }
    if (strlen(section) >= CFG_MAX_NAME) {
        cfg_set_error(cfg, 0, "section name too long");
        return -1;
    }
    return cfg_put(cfg, section, key, value, 0);
}

const char *config_get(const config *cfg, const char *section,
                       const char *key)
{
    const cfg_entry *e;

    if (cfg == NULL || key == NULL) {
        return NULL;
    }
    e = find_entry(cfg, section, key);
    return e != NULL ? e->value : NULL;
}

/**
 * @brief Fetch an integer value.
 *
 * @return The parsed value, or @p def if the key is missing or its value
 *         is not a valid integer.
 */
long config_get_int(const config *cfg, const char *section, const char *key,
                    long def)
{
    const char *raw = config_get(cfg, section, key);
    long v;

    if (raw == NULL || *raw == '\0') {
        return def;
    }
    errno = 0;
    v = atoi(raw);
    if (errno != 0) {
        return def;
    }
    return v;
}

/**
 * @brief Fetch a boolean value.
 *
 * Accepts true/false, yes/no, on/off and 1/0, case-insensitively.
 */
bool config_get_bool(const config *cfg, const char *section, const char *key,
                     bool def)
{
    static const char *const truthy[] = { "true", "yes", "on", "1" };
    static const char *const falsy[]  = { "false", "no", "off", "0" };
    const char *raw = config_get(cfg, section, key);
    char lowered[8];
    size_t i, len;

    if (raw == NULL) {
        return def;
    }
    len = strlen(raw);
    if (len == 0 || len >= sizeof(lowered)) {
        return def;
    }
    for (i = 0; i <= len; i++) {
        lowered[i] = (char)tolower((unsigned char)raw[i]);
    }
    for (i = 0; i < sizeof(truthy) / sizeof(truthy[0]); i++) {
        if (strcmp(lowered, truthy[i]) == 0) {
            return true;
        }
        if (strcmp(lowered, falsy[i]) == 0) {
            return false;
        }
    }
    return def;
}

double config_get_double(const config *cfg, const char *section,
                         const char *key, double def)
{
    const char *raw = config_get(cfg, section, key);
    char *end;
    double v;

    if (raw == NULL || *raw == '\0') {
        return def;
    }
    errno = 0;
    v = strtod(raw, &end);
    if (errno == ERANGE || end == raw) {
        return def;
    }
    while (isspace((unsigned char)*end)) {
        end++;
    }
    return *end == '\0' ? v : def;
}

const char *config_last_error(const config *cfg, int *line)
{
    if (cfg == NULL) {
        return "null config";
    }
    if (line != NULL) {
        *line = cfg->error_line;
    }
    return cfg->error;
}

/**
 * @brief Release @p cfg and every string it owns. NULL is accepted.
 */
void config_free(config *cfg)
{
    size_t i;

    if (cfg == NULL) {
        return;
    }
    for (i = 0; i < cfg->count; i++) {
        free(cfg->entries[i].value);
    }
    free(cfg->entries);
    free(cfg);
}
