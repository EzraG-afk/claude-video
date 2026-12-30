// Jarvis.app's program. It runs jarvis.py inside its own process, so macOS sees
// "Jarvis" (not Terminal or Python) asking for the microphone.
#include <dlfcn.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#define LIBPYTHON "libpython3.12.dylib"
#else
#include <unistd.h>
#define LIBPYTHON "libpython3.12.so.1.0"
#endif

int main(void) {
    char raw[PATH_MAX] = {0}, home[PATH_MAX], path[PATH_MAX + 64];
#ifdef __APPLE__
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size)) return 1;
#else
    if (readlink("/proc/self/exe", raw, sizeof raw - 1) < 0) return 1;
#endif
    if (!realpath(raw, home)) return 1;
    // <folder>/Jarvis.app/Contents/MacOS/Jarvis -> <folder>
    for (int i = 0; i < 4; i++) *strrchr(home, '/') = 0;

    snprintf(path, sizeof path, "%s/.runtime/python", home);
    setenv("PYTHONHOME", path, 1);
    snprintf(path, sizeof path, "%s/.runtime/packages", home);
    setenv("PYTHONPATH", path, 1);
    snprintf(path, sizeof path, "%s/.runtime/python/lib/" LIBPYTHON, home);
    void *python = dlopen(path, RTLD_NOW | RTLD_GLOBAL);
    if (!python) { fprintf(stderr, "%s\n", dlerror()); return 1; }
    int (*run)(int, char **) = (int (*)(int, char **))dlsym(python, "Py_BytesMain");
    if (!run) return 1;
    snprintf(path, sizeof path, "%s/jarvis.py", home);
    char *args[] = {raw, path, NULL};
    return run(2, args);
}
