void matmul(int n, const int *A, const int *B, int *C)
{
  for (int i = 0; i < n; i++)
    for (int j = 0; j < n; j++) {
      int acc = 0;
      for (int k = 0; k < n; k++)
        acc += A[i * n + k] * B[k * n + j];
      C[i * n + j] = acc;
    }
}
