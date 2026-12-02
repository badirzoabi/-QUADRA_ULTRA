void fir(int n_out, int taps, const int *h, const int *x, int *y)
{
  for (int k = 0; k < n_out; k++) {
    int acc = 0;
    for (int j = 0; j < taps; j++)
      acc += h[j] * x[k + j];
    y[k] = acc;
  }
}
