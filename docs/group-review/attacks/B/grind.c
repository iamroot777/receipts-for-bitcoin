/* grind.c: find 16 hex digits in the last block of a message so that its SHA-256 starts with four given bytes.
   usage: grind PREFIX_HEX TAIL_HEX WANT4_HEX THREADS      (PREFIX is a whole number of 64-byte blocks and then up to 12 bytes; the digits follow; then TAIL)
   prints the 16 digits. Uses the SHA extensions of the processor. */
#include <immintrin.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const uint32_t K[64] = {
0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};

static void compress(uint32_t st[8], const uint8_t *p) {
  const __m128i MASK = _mm_set_epi64x(0x0c0d0e0f08090a0bULL, 0x0405060700010203ULL);
  __m128i tmp = _mm_loadu_si128((__m128i *)&st[0]), s1 = _mm_loadu_si128((__m128i *)&st[4]);
  tmp = _mm_shuffle_epi32(tmp, 0xB1); s1 = _mm_shuffle_epi32(s1, 0x1B);
  __m128i s0 = _mm_alignr_epi8(tmp, s1, 8); s1 = _mm_blend_epi16(s1, tmp, 0xF0);
  __m128i a = s0, b = s1, w[4];
  for (int i = 0; i < 4; i++) w[i] = _mm_shuffle_epi8(_mm_loadu_si128((__m128i *)(p + 16 * i)), MASK);
  for (int r = 0; r < 16; r++) {
    __m128i m = _mm_add_epi32(w[0], _mm_loadu_si128((__m128i *)&K[4 * r]));
    s1 = _mm_sha256rnds2_epu32(s1, s0, m);
    s0 = _mm_sha256rnds2_epu32(s0, s1, _mm_shuffle_epi32(m, 0x0E));
    __m128i n = _mm_sha256msg1_epu32(w[0], w[1]);
    n = _mm_add_epi32(n, _mm_alignr_epi8(w[3], w[2], 4));
    n = _mm_sha256msg2_epu32(n, w[3]);
    w[0] = w[1]; w[1] = w[2]; w[2] = w[3]; w[3] = n;
  }
  s0 = _mm_add_epi32(s0, a); s1 = _mm_add_epi32(s1, b);
  tmp = _mm_shuffle_epi32(s0, 0x1B); s1 = _mm_shuffle_epi32(s1, 0xB1);
  s0 = _mm_blend_epi16(tmp, s1, 0xF0); s1 = _mm_alignr_epi8(s1, tmp, 8);
  _mm_storeu_si128((__m128i *)&st[0], s0); _mm_storeu_si128((__m128i *)&st[4], s1);
}

static uint32_t mid[8], want; static uint8_t last[64]; static size_t at; static volatile int done; static int threads; static char found[17];

static void *work(void *arg) {
  uint64_t id = (uint64_t)arg; uint8_t blk[64]; memcpy(blk, last, 64);
  static const char hex[] = "0123456789abcdef";
  for (uint64_t i = 0; !done; i++) {
    uint64_t v = (i * threads + id);
    for (int d = 15; d >= 0; d--) { blk[at + d] = hex[v & 15]; v >>= 4; }
    uint32_t st[8]; memcpy(st, mid, 32); compress(st, blk);
    if (st[0] == want) { done = 1; memcpy(found, blk + at, 16); return 0; }
  }
  return 0;
}

static size_t unhex(const char *s, uint8_t *out) { size_t n = strlen(s) / 2; for (size_t i = 0; i < n; i++) sscanf(s + 2 * i, "%2hhx", out + i); return n; }

int main(int c, char **v) {
  static uint8_t pre[8192], tail[64]; size_t np = unhex(v[1], pre), nt = unhex(v[2], tail); uint8_t w4[4]; unhex(v[3], w4); threads = atoi(v[4]);
  want = (uint32_t)w4[0] << 24 | w4[1] << 16 | w4[2] << 8 | w4[3];
  uint32_t init[8] = {0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19}; memcpy(mid, init, 32);
  size_t full = np / 64 * 64; for (size_t i = 0; i < full; i += 64) compress(mid, pre + i);
  at = np - full; memcpy(last, pre + full, at); size_t end = at + 16 + nt; if (end + 9 > 64) { fprintf(stderr, "does not fit\n"); return 1; }
  memcpy(last + at + 16, tail, nt); last[end] = 0x80; uint64_t bits = (np + 16 + nt) * 8; for (int i = 0; i < 8; i++) last[63 - i] = bits >> (8 * i);
  pthread_t t[64]; for (long i = 0; i < threads; i++) pthread_create(&t[i], 0, work, (void *)i); for (int i = 0; i < threads; i++) pthread_join(t[i], 0);
  puts(found); return 0;
}
