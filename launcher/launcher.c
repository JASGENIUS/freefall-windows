// Opens Freefall under its own name on a Mac.
//
// macOS gives the permissions for the screen, the keyboard and the microphone to the program that was opened, and takes
// them back when that program changes. So this is a program that never changes: it loads the Python that Freefall was
// installed with and runs Freefall in this same process. An update replaces what is loaded and not this, and the
// permissions stay.
//
// Contents/Resources/environment holds one line: the folder that uv installed Freefall in. Everything else is read from
// there at each start. scripts/build_launcher.py builds this file, and GitHub checks that it gives the same program.

#include <dirent.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <unistd.h>

#define FIXED_WORDS 6
#define BY_HELPER "--by-update-helper"
#define LOCK "Library/Application Support/Freefall for Mac/updates/changing.lock"

static const char *const HELP =
    "Its files are missing or damaged. Install it again: github.com/JASGENIUS/freefall-windows";

// A question box without a window of our own. CoreFoundation is only loaded when something is wrong.
static int fail(const char *why) {
    fprintf(stderr, "Freefall cannot start: %s\n", why);
    void *cf = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", RTLD_LAZY);
    if (!cf || getenv("FREEFALL_NO_ALERT")) return 1;
    const void *(*text)(const void *, const char *, unsigned) = dlsym(cf, "CFStringCreateWithCString");
    int (*notice)(double, unsigned long, const void *, const void *, const void *, const void *, const void *) =
        dlsym(cf, "CFUserNotificationDisplayNotice");
    if (text && notice) {
        const unsigned utf8 = 0x08000100;
        notice(0, 0, NULL, NULL, NULL, text(NULL, "Freefall cannot start", utf8), text(NULL, HELP, utf8));
    }
    return 1;
}

static int read_line(const char *path, const char *key, char *out, size_t size) {
    FILE *file = fopen(path, "r");
    if (!file) return 0;
    char line[PATH_MAX + 64];
    int found = 0;
    size_t length = strlen(key);
    while (!found && fgets(line, sizeof line, file)) {
        line[strcspn(line, "\r\n")] = 0;
        if (strncmp(line, key, length)) continue;
        found = line[length] == '/' && strlcpy(out, line + length, size) < size;
    }
    fclose(file);
    return found;
}

// "python3.12", from the environment's own lib folder.
static int python_name(const char *environment, char *out, size_t size) {
    char lib[PATH_MAX];
    snprintf(lib, sizeof lib, "%s/lib", environment);
    DIR *folder = opendir(lib);
    if (!folder) return 0;
    int found = 0;
    for (struct dirent *entry; !found && (entry = readdir(folder));)
        found = !strncmp(entry->d_name, "python3.", 8) && strlcpy(out, entry->d_name, size) < size;
    closedir(folder);
    return found;
}

// The Python of uv, of Homebrew and of python.org each keep the library somewhere else.
static void *load_python(const char *home, const char *name) {
    const char *const places[] = {"%s/../lib/lib%s.dylib", "%s/../Python",
                                  "%s/../Frameworks/Python.framework/Versions/Current/Python"};
    char path[PATH_MAX];
    for (size_t i = 0; i < sizeof places / sizeof *places; i++) {
        snprintf(path, sizeof path, places[i], home, name);
        if (access(path, R_OK)) continue;
        void *library = dlopen(path, RTLD_NOW | RTLD_GLOBAL);
        if (library) return library;
        fprintf(stderr, "%s\n", dlerror());
    }
    return NULL;
}

static int ends_with(const char *text, const char *end) {
    size_t length = strlen(text), last = strlen(end);
    return length >= last && !strcmp(text + length - last, end);
}

// The Mac went off in the middle of an update. The old Freefall then waits beside its folder as ".freefall-win-1a2b3c4d"
// (update_helper.py), and nobody holds the lock of the update any more. It goes back to where it was.
static void put_back(const char *environment) {
    char path[PATH_MAX], parent[PATH_MAX], start[NAME_MAX], before[PATH_MAX] = "";
    const char *user = getenv("HOME");
    if (!user || strlcpy(parent, environment, sizeof parent) >= sizeof parent) return;
    char *slash = strrchr(parent, '/');
    if (!slash) return;
    snprintf(start, sizeof start, ".%s-", slash + 1);
    *slash = 0;
    snprintf(path, sizeof path, "%s/%s", user, LOCK);
    int lock = open(path, O_RDWR | O_CLOEXEC);
    if (lock < 0) return;  // there never was an update
    DIR *folder = flock(lock, LOCK_EX | LOCK_NB) ? NULL : opendir(parent);
    for (struct dirent *entry; folder && !*before && (entry = readdir(folder));) {
        if (strncmp(entry->d_name, start, strlen(start)) || ends_with(entry->d_name, "-broken")) continue;
        snprintf(path, sizeof path, "%s/%s/pyvenv.cfg", parent, entry->d_name);
        if (!access(path, R_OK)) snprintf(before, sizeof before, "%s/%s", parent, entry->d_name);
    }
    if (folder) closedir(folder);
    if (*before) {
        snprintf(path, sizeof path, "%s-broken", before);
        rename(environment, path);  // fails when there is nothing, and then nothing is in the way
        rename(before, environment);
    }
    close(lock);
}

int main(int argc, char **argv) {
    char self[PATH_MAX], real[PATH_MAX], path[PATH_MAX], environment[PATH_MAX], home[PATH_MAX], name[32];
    uint32_t size = sizeof self;
    if (_NSGetExecutablePath(self, &size) || !realpath(self, real)) return fail("its own folder was not found");
    char *slash = strrchr(real, '/');
    if (!slash) return fail("its own folder was not found");
    *slash = 0;
    snprintf(path, sizeof path, "%s/../Resources/environment", real);
    if (!read_line(path, "", environment, sizeof environment)) return fail("it does not know where it is installed");
    put_back(environment);
    snprintf(path, sizeof path, "%s/pyvenv.cfg", environment);
    if (!read_line(path, "home = ", home, sizeof home) || !python_name(environment, name, sizeof name))
        return fail("the folder it is installed in is not complete");
    void *library = load_python(home, name);
    int (*run)(int, char **) = library ? (int (*)(int, char **))dlsym(library, "Py_BytesMain") : NULL;
    if (!run) return fail("Python did not load");

    char program[PATH_MAX];
    snprintf(program, sizeof program, "%s/bin/python", environment);
    char *words[FIXED_WORDS] = {0};
    int count = 0;
    words[count++] = program;
    words[count++] = "-I";
    words[count++] = "-m";
    words[count++] = "freefall_win.main";
    // Nothing else is passed on. Any program can open this one with words of its own, and must not get Freefall to do
    // something with the permissions that the user gave to Freefall alone.
    for (int i = 1; i < argc && count < FIXED_WORDS - 1; i++)
        if (!strcmp(argv[i], BY_HELPER)) words[count++] = BY_HELPER;
    return run(count, words);
}
