"""Coordinates for drawing a grid. The grid files have none, so buses are placed such that
distances on the drawing follow the number of lines between them (stress majorization)."""
import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components, shortest_path


def bus_positions(n, lines, iterations=120):
    """n buses, lines as index pairs -> array (n, 2) in 0..1; the same input gives the same drawing."""
    if n == 1:
        return np.array([[0.5, 0.5]])
    a = np.array(lines, int).reshape(-1, 2)
    A = sp.coo_matrix((np.ones(len(a)), (a[:, 0], a[:, 1])), shape=(n, n)).tocsr()
    D = shortest_path(A, directed=False, unweighted=True)
    if connected_components(A, directed=False)[0] > 1:
        far = D[np.isfinite(D)].max() + 2
        D[~np.isfinite(D)] = far
    if n > 600:
        iterations = 40
    # start: classical scaling
    B = -0.5 * (D ** 2 - (D ** 2).mean(0) - (D ** 2).mean(1)[:, None] + (D ** 2).mean())
    w, v = np.linalg.eigh(B) if n <= 600 else sp.linalg.eigsh(B, 2, v0=np.ones(n))
    X = v[:, -2:] * np.sqrt(np.maximum(w[-2:], 1e-9))
    X = X + 1e-3 * np.random.default_rng(1).standard_normal(X.shape)
    W = 1.0 / np.maximum(D, 1) ** 2
    np.fill_diagonal(W, 0)
    diag = W.sum(1)
    for _ in range(iterations):
        d = np.sqrt(((X[:, None] - X[None]) ** 2).sum(-1)) if n <= 1200 else _distances(X)
        np.fill_diagonal(d, 1)
        R = W * D / np.maximum(d, 1e-6)
        X = (W @ X + R.sum(1)[:, None] * X - R @ X) / diag[:, None]
    X -= X.mean(0)
    u, _, vt = np.linalg.svd(X, full_matrices=False)     # longest direction horizontal
    X = X @ vt.T
    lo, hi = X.min(0), X.max(0)
    return (X - lo) / np.maximum(hi - lo, 1e-9)


def _distances(X):
    s = (X ** 2).sum(1)
    return np.sqrt(np.maximum(s[:, None] + s[None] - 2 * X @ X.T, 0))
