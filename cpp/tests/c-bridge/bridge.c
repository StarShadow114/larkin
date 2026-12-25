/* Phase 5 C-side counterpart for the Larkin C ABI demo. */
#include <stdint.h>
#include <stdio.h>

int64_t c_add(int64_t a, int64_t b) { return a + b; }

void c_show(int64_t value) {
    printf("c_show: %lld\n", (long long)value);
}

extern void larkin_main(void);

int main(void) {
    larkin_main();
    return 0;
}
