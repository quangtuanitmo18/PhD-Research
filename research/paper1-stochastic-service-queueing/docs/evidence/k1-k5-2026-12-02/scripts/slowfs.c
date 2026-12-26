/* slowfs: LD_PRELOAD shim for the K1-K5 checks (reviewer ruling 2026-12-02). Scratch tool, never in src.
 *
 * Adds a fixed delay to file operations on paths under SLOWFS_PREFIX, to emulate the fuse network volume
 * (mfs#euro.runpod.net) on which T9's D4 tests had their basetemp. Every delayed call is logged as one
 * line to SLOWFS_LOG: "<monotonic_ns> <pid> <tid> <op> <delay_us> <elapsed_us> <path-or-fd>", so the log is
 * also a per-thread blocking-call tracer for these operations.
 *
 * Delays (microseconds, env, default 0):
 *   SLOWFS_OPEN_US    every open/openat of a path under the prefix (read or write)
 *   SLOWFS_WRITE_US   every write/pwrite on an fd opened under the prefix
 *   SLOWFS_READ_US    every read/pread on such an fd
 *   SLOWFS_FSYNC_US   fsync/fdatasync on such an fd
 *   SLOWFS_CLOSE_US   close of such an fd that was opened for writing (fuse flush)
 *   SLOWFS_RENAME_US  rename/renameat/renameat2 whose source or target is under the prefix
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define MAXFD 65536
static _Atomic unsigned char fdflag[MAXFD]; /* 0 none, 1 under prefix (read), 2 under prefix (write) */
static const char *prefix;
static size_t prefix_len;
static long d_open, d_write, d_read, d_fsync, d_close, d_rename;
static int logfd = -1;
static int ready;

static int (*r_open)(const char *, int, ...);
static int (*r_open64)(const char *, int, ...);
static int (*r_openat)(int, const char *, int, ...);
static int (*r_openat64)(int, const char *, int, ...);
static ssize_t (*r_write)(int, const void *, size_t);
static ssize_t (*r_pwrite)(int, const void *, size_t, off_t);
static ssize_t (*r_pwrite64)(int, const void *, size_t, off_t);
static ssize_t (*r_read)(int, void *, size_t);
static ssize_t (*r_pread)(int, void *, size_t, off_t);
static ssize_t (*r_pread64)(int, void *, size_t, off_t);
static int (*r_fsync)(int);
static int (*r_fdatasync)(int);
static int (*r_close)(int);
static int (*r_rename)(const char *, const char *);
static int (*r_renameat)(int, const char *, int, const char *);
static int (*r_renameat2)(int, const char *, int, const char *, unsigned int);

static long envl(const char *k) { const char *v = getenv(k); return v ? atol(v) : 0; }

__attribute__((constructor)) static void init(void) {
    r_open = dlsym(RTLD_NEXT, "open"); r_open64 = dlsym(RTLD_NEXT, "open64");
    r_openat = dlsym(RTLD_NEXT, "openat"); r_openat64 = dlsym(RTLD_NEXT, "openat64");
    r_write = dlsym(RTLD_NEXT, "write"); r_pwrite = dlsym(RTLD_NEXT, "pwrite"); r_pwrite64 = dlsym(RTLD_NEXT, "pwrite64");
    r_read = dlsym(RTLD_NEXT, "read"); r_pread = dlsym(RTLD_NEXT, "pread"); r_pread64 = dlsym(RTLD_NEXT, "pread64");
    r_fsync = dlsym(RTLD_NEXT, "fsync"); r_fdatasync = dlsym(RTLD_NEXT, "fdatasync"); r_close = dlsym(RTLD_NEXT, "close");
    r_rename = dlsym(RTLD_NEXT, "rename"); r_renameat = dlsym(RTLD_NEXT, "renameat"); r_renameat2 = dlsym(RTLD_NEXT, "renameat2");
    prefix = getenv("SLOWFS_PREFIX");
    prefix_len = prefix ? strlen(prefix) : 0;
    d_open = envl("SLOWFS_OPEN_US"); d_write = envl("SLOWFS_WRITE_US"); d_read = envl("SLOWFS_READ_US");
    d_fsync = envl("SLOWFS_FSYNC_US"); d_close = envl("SLOWFS_CLOSE_US"); d_rename = envl("SLOWFS_RENAME_US");
    const char *lp = getenv("SLOWFS_LOG");
    if (lp && prefix_len) logfd = r_open(lp, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    ready = 1;
}

static long long now_ns(void) { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return ts.tv_sec * 1000000000LL + ts.tv_nsec; }

static int under(const char *p) {
    if (!prefix_len || !p) return 0;
    if (p[0] == '/') return strncmp(p, prefix, prefix_len) == 0;
    char cwd[4096];
    if (!getcwd(cwd, sizeof cwd)) return 0;
    return strncmp(cwd, prefix, prefix_len) == 0;
}

static void slow(long us, const char *op, const char *what, long long t0) {
    if (us > 0) { struct timespec ts = {us / 1000000, (us % 1000000) * 1000}; while (nanosleep(&ts, &ts) == -1 && errno == EINTR) {} }
    if (logfd >= 0) {
        char buf[600];
        long long t1 = now_ns();
        int n = snprintf(buf, sizeof buf, "%lld %d %ld %s %ld %lld %s\n", t1, getpid(), (long)syscall(SYS_gettid), op, us,
                         (t1 - t0) / 1000, what ? what : "-");
        if (n > 0) r_write(logfd, buf, (size_t)(n < (int)sizeof buf ? n : (int)sizeof buf - 1));
    }
}

static void mark(int fd, int flags) {
    if (fd >= 0 && fd < MAXFD) atomic_store(&fdflag[fd], (flags & (O_WRONLY | O_RDWR | O_APPEND | O_CREAT | O_TRUNC)) ? 2 : 1);
}
static int flagof(int fd) { return (fd >= 0 && fd < MAXFD && fd != logfd) ? atomic_load(&fdflag[fd]) : 0; }
static void fdname(int fd, char *out, size_t n) { snprintf(out, n, "fd=%d", fd); }

#define OPEN_BODY(REAL, ...)                                                   \
    mode_t mode = 0;                                                           \
    if (flags & (O_CREAT | O_TMPFILE)) { va_list ap; va_start(ap, flags); mode = va_arg(ap, int); va_end(ap); } \
    long long t0 = now_ns();                                                   \
    int fd = REAL(__VA_ARGS__, flags, mode);                                   \
    if (ready && under(path)) { if (fd >= 0) mark(fd, flags); slow(d_open, (flags & (O_WRONLY | O_RDWR)) ? "open_w" : "open_r", path, t0); } \
    else if (fd >= 0 && fd < MAXFD) atomic_store(&fdflag[fd], 0);              \
    return fd;

int open(const char *path, int flags, ...) { OPEN_BODY(r_open, path) }
int open64(const char *path, int flags, ...) { OPEN_BODY(r_open64, path) }
int openat(int dirfd, const char *path, int flags, ...) { OPEN_BODY(r_openat, dirfd, path) }
int openat64(int dirfd, const char *path, int flags, ...) { OPEN_BODY(r_openat64, dirfd, path) }

#define FD_OP(DELAY, NAME, CALL)                                               \
    long long t0 = now_ns();                                                   \
    __typeof__(CALL) rv = CALL;                                                \
    if (ready && flagof(fd)) { char w[32]; fdname(fd, w, sizeof w); slow(DELAY, NAME, w, t0); } \
    return rv;

ssize_t write(int fd, const void *b, size_t n) { FD_OP(d_write, "write", r_write(fd, b, n)) }
ssize_t pwrite(int fd, const void *b, size_t n, off_t o) { FD_OP(d_write, "write", r_pwrite(fd, b, n, o)) }
ssize_t pwrite64(int fd, const void *b, size_t n, off_t o) { FD_OP(d_write, "write", r_pwrite64(fd, b, n, o)) }
ssize_t read(int fd, void *b, size_t n) { FD_OP(d_read, "read", r_read(fd, b, n)) }
ssize_t pread(int fd, void *b, size_t n, off_t o) { FD_OP(d_read, "read", r_pread(fd, b, n, o)) }
ssize_t pread64(int fd, void *b, size_t n, off_t o) { FD_OP(d_read, "read", r_pread64(fd, b, n, o)) }
int fsync(int fd) { FD_OP(d_fsync, "fsync", r_fsync(fd)) }
int fdatasync(int fd) { FD_OP(d_fsync, "fsync", r_fdatasync(fd)) }

int close(int fd) {
    int f = flagof(fd);
    if (fd >= 0 && fd < MAXFD) atomic_store(&fdflag[fd], 0);
    long long t0 = now_ns();
    int rv = r_close(fd);
    if (ready && f == 2) { char w[32]; fdname(fd, w, sizeof w); slow(d_close, "close_w", w, t0); }
    return rv;
}

int rename(const char *a, const char *b) {
    long long t0 = now_ns(); int rv = r_rename(a, b);
    if (ready && (under(a) || under(b))) slow(d_rename, "rename", b, t0);
    return rv;
}
int renameat(int da, const char *a, int db, const char *b) {
    long long t0 = now_ns(); int rv = r_renameat(da, a, db, b);
    if (ready && (under(a) || under(b))) slow(d_rename, "rename", b, t0);
    return rv;
}
int renameat2(int da, const char *a, int db, const char *b, unsigned int fl) {
    long long t0 = now_ns(); int rv = r_renameat2(da, a, db, b, fl);
    if (ready && (under(a) || under(b))) slow(d_rename, "rename", b, t0);
    return rv;
}
