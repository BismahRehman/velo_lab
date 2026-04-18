from sklearn.decomposition import PCA, KernelPCA

def apply_pca(X_train_scaled, X_test_scaled, enable_pca, pca_type, pca_variance):

    if enable_pca == 'Y':
        if pca_type == 'linear':
            # Linear PCA: No randomness, results are deterministic
            pca = PCA(n_components=pca_variance, random_state=42)
            X_train_pca = pca.fit_transform(X_train_scaled)
            X_test_pca = pca.transform(X_test_scaled)
        elif pca_type == 'nonlinear':
            # Approximate number of components from variance using linear PCA
            if pca_variance <= 1.0:
                linear_pca = PCA(n_components=pca_variance, random_state=42)
                linear_pca.fit(X_train_scaled)
                n_components = linear_pca.n_components_  # Get actual component count
            else:
                n_components = int(pca_variance)  # Use explicit component count if >1

            # Apply Kernel PCA with fixed random state for reproducibility
            pca = KernelPCA(kernel='rbf', n_components=n_components, random_state=42)
            X_train_pca = pca.fit_transform(X_train_scaled)
            X_test_pca = pca.transform(X_test_scaled)
        else:
            raise ValueError("Invalid PCA type. Choose 'linear' or 'nonlinear'.")
    else:
        X_train_pca = X_train_scaled
        X_test_pca = X_test_scaled

    return X_train_pca, X_test_pca