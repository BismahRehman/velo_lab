from sklearn.preprocessing import MinMaxScaler, StandardScaler, MaxAbsScaler, RobustScaler, Normalizer

def normalize_data(X_train, X_test, norm_method):

    scalers = {
        'minmax': MinMaxScaler(),
        'zscore': StandardScaler(),
        'maxabs': MaxAbsScaler(),
        'robust': RobustScaler(),
        'l2': Normalizer(norm='l2')
    }

    if norm_method in scalers:
        scaler = scalers[norm_method]
        X_train_scaled = scaler.fit_transform(X_train)
        X_test_scaled = scaler.transform(X_test)
    else:
        X_train_scaled = X_train
        X_test_scaled = X_test

    return X_train_scaled, X_test_scaled