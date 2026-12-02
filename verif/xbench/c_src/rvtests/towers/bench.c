// Driver: the suite's own main(), renamed, called by the benchmark harness.
#define main bench_main
#include "towers_main.c"
#undef main
int bench(void) { return bench_main(0, 0); }
