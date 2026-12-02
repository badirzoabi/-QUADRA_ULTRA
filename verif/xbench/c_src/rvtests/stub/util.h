// Minimal stand-in for riscv-tests common/util.h (no CSRs, no printf).
// verify() is copied verbatim from common/util.h (fbf2e99).
#ifndef QU_UTIL_H
#define QU_UTIL_H
#include <stddef.h>
#include <stdint.h>
#define static_assert(cond) switch(0) { case 0: case !!(long)(cond): ; }
static inline void setStats(int enable) { (void)enable; }
static int verify(int n, const volatile int* test, const int* verify)
{
  int i;
  // Unrolled for faster verification
  for (i = 0; i < n/2*2; i+=2)
  {
    int t0 = test[i], t1 = test[i+1];
    int v0 = verify[i], v1 = verify[i+1];
    if (t0 != v0) return i+1;
    if (t1 != v1) return i+2;
  }
  if (n % 2 != 0 && test[n-1] != verify[n-1])
    return n;
  return 0;
}
#endif
