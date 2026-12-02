int dot(int n, const int *a, const int *b)
{
  int s = 0;
  for (int i = 0; i < n; i++)
    s += a[i] * b[i];
  return s;
}
