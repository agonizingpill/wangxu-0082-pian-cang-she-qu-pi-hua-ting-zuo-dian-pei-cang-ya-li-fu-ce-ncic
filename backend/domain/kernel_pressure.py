"""Learn a nonlinear pressure representation and quantify reconstruction residual."""
from hashlib import sha256
import json

import numpy as np
from sklearn.decomposition import KernelPCA
from sklearn.preprocessing import StandardScaler
from core.errors import DomainError


def reconstruct(history, points):
    values = np.array([row["meter_points"] for row in history])
    if len(values)<12:
        raise DomainError(409,"Same hull profile and load need at least twelve calibration maps")
    normalizer = StandardScaler().fit(values)
    reference = normalizer.transform(values)
    model = KernelPCA(n_components=3,kernel="rbf",gamma=.13,fit_inverse_transform=True,alpha=.07,random_state=78)
    train_rep = model.fit_transform(reference)
    trained_residual = np.sqrt(np.mean(np.square(model.inverse_transform(train_rep)-reference),axis=1))
    threshold = max(.45,float(np.quantile(trained_residual,.9)*1.8))
    x = normalizer.transform([points])
    coordinates = model.transform(x)
    inverse = model.inverse_transform(coordinates)
    residual = float(np.sqrt(np.mean(np.square(x-inverse))))
    samples = normalizer.inverse_transform(inverse)[0]
    digest = sha256(json.dumps(history,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return samples.tolist(),coordinates[0].tolist(),residual,threshold,digest
