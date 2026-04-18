EXPECTED_HYPERPARAMS = {
        'xgboost': {
            'n_estimators': 100,          # Number of boosting rounds (Typical range: 100-1000)
            'learning_rate': 0.3,        # Learning rate (eta) (Typical range: 0.01-0.3)
            'max_depth': 6,               # Maximum depth of each tree (Typical range: 3-10)
            'min_child_weight': 1,        # Minimum sum of instance weight (hessian) in a child (Typical range: 1-10)
            'subsample': 1.0,             # Fraction of training data to use for each tree (Typical range: 0.5-1.0)
            'colsample_bytree': 1.0,      # Fraction of features to consider for each tree (Typical range: 0.5-1.0)
            'gamma': 0,                 # Minimum loss reduction required to make a split (Typical range: 0-5)
            'reg_alpha': 0,             # L1 regularization term on weights (Typical range: 0-10)
            'reg_lambda': 1,            # L2 regularization term on weights (Typical range: 0-10)
            'scale_pos_weight': 1,        # Balancing of positive and negative weights (Typical range: 1-100, depending on class imbalance)
            'objective': 'binary:logistic', # For binary classification (Choose according to the task)
            'max_bin': 256                # Maximum number of bins for histogram-based splits (Typical range: 128-512)
        },
        'random_forest': {
            'n_estimators': 100,          # Number of trees in the forest (Typical range: 100-1000)
            'max_depth': None,               # Maximum depth of each tree (Typical range: None or 3-30; None allows full depth)
            'min_samples_split': 2,       # Minimum number of samples required to split an internal node (Typical range: 2-10)
            'min_samples_leaf': 1,        # Minimum number of samples required to be at a leaf node (Typical range: 1-5)
            'max_features': None,       # Number of features to consider when looking for the best split (Typical values: 'sqrt', 'log2', None)
            'bootstrap': True,            # Whether to use bootstrapped samples for building trees (Typical values: True, False)
            'criterion': 'gini',          # Function to measure the quality of a split (Typical values: 'gini', 'entropy')
            'class_weight': None,   # Weights associated with classes (Typical values: None, 'balanced', 'balanced_subsample')
            'oob_score': False,           # Whether to use out-of-bag samples to estimate accuracy (Typical values: True, False)
        },
        'lightgbm': {
            'n_estimators': 100,          # Number of boosting rounds (Typical range: 100-2000)
            'learning_rate': 0.1,          # Learning rate (Typical range: 0.01-0.3)
            'num_leaves': 31,              # Maximum number of leaves in each tree (Typical range: 31-256; larger values increase model complexity)
            'max_depth': -1,                # Maximum depth of each tree (Typical range: -1 or 3-15; -1 means no limit)
            'min_child_samples': 20,       # Minimum number of data points in a leaf (Typical range: 10-100; larger values reduce overfitting)
            'subsample': 1.0,              # Fraction of training data to use for each tree (Typical range: 0.5-1.0)
            'colsample_bytree': 1.0,       # Fraction of features to consider for each tree (Typical range: 0.5-1.0)
            'lambda_l1': 0,              # L1 regularization term on weights (Typical range: 0-10; higher values reduce model complexity)
            'lambda_l2': 0,              # L2 regularization term on weights (Typical range: 0-10; higher values reduce overfitting)
            'objective': 'binary',         # Loss function for binary classification (Typical values: 'binary', 'multiclass', 'regression')
            'scale_pos_weight': 1          # Balancing of positive and negative weights (Typical range: 1-100; use for imbalanced datasets)
        },
        'svm': {
            'C': 1.0,                # Regularization parameter (Typical range: 0.01-100)
            'kernel': 'rbf',          # Specifies the kernel type (Typical options: 'linear', 'poly', 'rbf', 'sigmoid')
            'gamma': 'scale',         # Kernel coefficient for 'rbf', 'poly', and 'sigmoid' (Typical options: 'scale', 'auto', or a float value)
            'degree': 3,              # Degree of the polynomial kernel function ('poly') (Typical range: 2-5)
            'coef0': 0.0,             # Independent term in kernel function for 'poly' and 'sigmoid' (Typical range: 0-10)
            'shrinking': True,        # Whether to use the shrinking heuristic (Typical values: True, False)
            'tol': 1e-3,              # Tolerance for stopping criteria (Typical range: 1e-4 to 1e-2)
            'max_iter': -1            # Maximum number of iterations (Typical values: -1 (no limit) or a positive integer)
        },
        'gbm': {
            'n_estimators': 100,              # Number of boosting rounds (Typical range: 100-1000)
            'learning_rate': 0.1,             # Learning rate (shrinkage) (Typical range: 0.01-0.3)
            'max_depth': 3,                   # Maximum depth of each tree (Typical range: 3-10)
            'min_samples_split': 2,           # Minimum number of samples required to split a node (Typical range: 2-10)
            'min_samples_leaf': 1,            # Minimum number of samples required to be at a leaf node (Typical range: 1-5)
            'subsample': 1.0,                 # Fraction of training data used for each tree (Typical range: 0.5-1.0)
            'max_features': None,             # Number of features to consider when looking for the best split (Typical options: 'sqrt', 'log2', None)
            'loss': 'log_loss',               # Loss function to optimize (Typical options: 'exponential' or 'log_loss')
            'criterion': 'squared_error',      # Function to measure quality of a split (Typical options: 'friedman_mse', 'squared_error')
            'min_impurity_decrease': 0.0,     # Minimum impurity decrease required to split a node (Typical range: 0-0.1)
            'warm_start': False,              # Reuse previous results to add more estimators (Typical values: True, False)
            'validation_fraction': 0.1,       # Fraction of training data to use as validation data (Typical range: 0.1-0.3, relevant if 'n_iter_no_change' is used)
            'n_iter_no_change': 5,          # Number of iterations with no improvement for early stopping (Typical range: 5-20, used with 'validation_fraction')
            'tol': 1e-4
        },
        'logistic_regression': {
            'penalty': 'l2',                # Regularization type (Typical options: 'l1', 'l2', 'elasticnet', 'none')
            'C': 1.0,                       # Inverse of regularization strength (Typical range: 0.001-100)
            'solver': 'saga',               # Optimization algorithm to use (Typical options: 'lbfgs', 'liblinear', 'saga', 'newton-cg')
            'max_iter': 100,                # Maximum number of iterations for convergence (Typical range: 50-1000)
            'tol': 0.0001,                  # Tolerance for stopping criteria (Typical range: 1e-5 to 1e-3)
            'fit_intercept': True,          # Whether to include an intercept (Typical values: True, False)
            'class_weight': None,           # Adjusts weights for classes (Typical options: None, 'balanced', dict of class weights)
            'multi_class': 'auto',          # Multi-class strategy (Typical options: 'auto', 'ovr', 'multinomial')
            'l1_ratio': None                # Elastic net mixing parameter (Typical range: 0-1, used only with 'elasticnet' penalty)
        },
        'catboost': {
            'iterations': 100,              # Number of boosting rounds (Typical range: 100-1000)
            'learning_rate': 0.03,           # Learning rate (Typical range: 0.01-0.3)
            'depth': 6,                     # Depth of each tree (Typical range: 3-10)
            'l2_leaf_reg': 3.0,             # L2 regularization term on leaf weights (Typical range: 1-10)
            'border_count': 254,            # Number of splits for numerical features (Typical range: 32-255)
            'bootstrap_type': 'Bayesian',   # Type of sampling for bootstrapping (Typical options: 'Bayesian', 'Bernoulli', 'No', 'Poisson')
            'bagging_temperature': 1.0,     # Temperature for Bayesian bootstrap (Typical range: 0-10, used with 'Bayesian')
            'random_strength': 1.0,         # Strength of random feature weights for splits (Typical range: 0-10)
            'early_stopping_rounds': 10    # Stops training if no improvement is observed (Typical range: 10-100)
        },
        'lstm': {
            'sequence_length': 2,
            'layers': [64, 64],
            'dropout': [0.2, 0.2],
            'recurrent_dropout': [0, 0], # don't change, keep as 0
            'output_units': 1,
            'output_activation': 'sigmoid',
            'optimizer': 'adam',
            'loss': 'binary_crossentropy',
            'epochs': 30,
            'batch_size': 512,
            'learning_rate': 0.005,
            'lstm_activation': 'tanh'
        },
        'rnn': {
            'sequence_length': 2,
            'layers': [64, 64],
            'dropout': [0.2, 0.2],
            'recurrent_dropout': [0, 0],
            'output_units': 1,
            'output_activation': 'sigmoid',
            'optimizer': 'adam',
            'loss': 'binary_crossentropy',
            'epochs': 30,
            'batch_size': 64,
            'learning_rate': 0.001,
            'rnn_activation': 'tanh'
        },
        'dnn': {
            'layers': [256, 128, 64],
            'dropout': [0.2, 0.2],
            'output_units': 1,
            'output_activation': 'sigmoid',
            'optimizer': 'adam',
            'loss': 'binary_crossentropy',
            'epochs': 30,
            'batch_size': 64,
            'learning_rate': 0.001
        },
        'cnn': {
            'filters': [32, 64],
            'kernel_size': 3,
            'conv_activation': 'relu',
            'pooling': 'max',
            'dense_layers': [64],
            'dropout': [0.2],
            'output_units': 1,
            'output_activation': 'sigmoid',
            'optimizer': 'adam',
            'loss': 'binary_crossentropy',
            'epochs': 30,
            'batch_size': 64,
            'learning_rate': 0.001
        },
        "knn": {
            "n_neighbors": 5,  # Number of neighbors to use (Typical range: 1–50)
            "weights": "uniform",  # Weight function used in prediction (Typical options: 'uniform', 'distance')
            "algorithm": "auto",  # Algorithm used to compute nearest neighbors (Typical options: 'auto', 'ball_tree', 'kd_tree', 'brute')
            "leaf_size": 30,  # Leaf size passed to BallTree or KDTree (Typical range: 10–100)
            "p": 2,  # Power parameter for the Minkowski metric (2 = Euclidean, 1 = Manhattan)
            "metric": "minkowski",  # Distance metric (Typical options: 'minkowski', 'euclidean', 'manhattan', 'chebyshev')
            "metric_params": None,  # Additional parameters for the metric (if any)
            "n_jobs": -1,  # Number of parallel jobs to run (-1 means all cores)
        },
        "ann": {
            "hidden_layer_sizes": [128, 64],  # Neurons per hidden layer
            "activation": "relu",  # Hidden layer activation function
            "solver": "adam",  # Optimization algorithm
            "alpha": 0.0001,  # L2 regularization strength
            "learning_rate": "adaptive",  # Learning rate schedule
            "learning_rate_init": 0.001,  # Initial learning rate
            "max_iter": 200,  # Maximum training iterations
            "batch_size": "auto",  # Minibatch size
            "early_stopping": True,  # Stop when validation score stagnates
            "validation_fraction": 0.1,  # Validation split for early stopping
            "shuffle": True,  # Shuffle samples each iteration
        },

    }

def validate_hyperparams(models_to_run, models_parameters=EXPECTED_HYPERPARAMS):
    for model in models_to_run:
        if model in models_parameters:
            expected_params = EXPECTED_HYPERPARAMS.get(model)
            provided_params = models_parameters[model] if model in models_parameters else {}
            
            if not expected_params:
                return False, f"Model '{model}' is not recognized."
            
            # Use default parameters for missing ones
            for param in expected_params:
                if param not in provided_params:
                    provided_params[param] = EXPECTED_HYPERPARAMS[model][param]

            # Validate provided parameters against expected
            for param in provided_params:
                if param not in expected_params:
                    return False, f"Hyperparameter '{param}' is not valid for model '{model}'."
        else:
            # If the model is not included in the provided hyperparameters, use defaults
            if model in EXPECTED_HYPERPARAMS:
                models_parameters[model] = EXPECTED_HYPERPARAMS[model]
            else:
                return False, f"Model '{model}' is not included in the provided hyperparameters."
    
    return True, "All hyperparameters are valid.", models_parameters  # Return the updated models_parameters