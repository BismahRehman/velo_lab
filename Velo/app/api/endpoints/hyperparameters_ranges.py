from fastapi import APIRouter

router = APIRouter()

hyperparameter_ranges = {
    'xgboost': {
        'n_estimators': {'type': 'int', 'range': [100, 1000], 'default': 100, 'description': 'Number of boosting rounds'},
        'learning_rate': {'type': 'float', 'range': [0.01, 0.3], 'default': 0.3, 'description': 'Learning rate (eta)'},
        'max_depth': {'type': 'int', 'range': [3, 10], 'default': 6, 'description': 'Maximum depth of each tree'},
        'min_child_weight': {'type': 'int', 'range': [1, 10], 'default': 1, 'description': 'Minimum sum of instance weight in a child'},
        'subsample': {'type': 'float', 'range': [0.5, 1.0], 'default': 1.0, 'description': 'Fraction of training data to use for each tree'},
        'colsample_bytree': {'type': 'float', 'range': [0.5, 1.0], 'default': 1.0, 'description': 'Fraction of features to consider for each tree'},
        'gamma': {'type': 'float', 'range': [0, 5], 'default': 0, 'description': 'Minimum loss reduction required to make a split'},
        'reg_alpha': {'type': 'float', 'range': [0, 10], 'default': 0, 'description': 'L1 regularization term on weights'},
        'reg_lambda': {'type': 'float', 'range': [0, 10], 'default': 1.0, 'description': 'L2 regularization term on weights'},
        'scale_pos_weight': {'type': 'int', 'range': [1, 100], 'default': 1, 'description': 'Balancing of positive and negative weights'},
        'objective': {'type': 'categorical', 'options': ['binary:logistic'], 'default': 'binary:logistic', 'description': 'Objective function'},
        'max_bin': {'type': 'int', 'range': [128, 512], 'default': 256, 'description': 'Maximum number of bins for histogram-based splits'}
    },
    'random_forest': {
        'n_estimators': {'type': 'int', 'range': [100, 1000], 'default': 100, 'description': 'Number of trees in the forest'},
        'max_depth': {'type': 'int', 'range': [3, 30], 'default': None, 'description': 'Maximum depth of each tree'},
        'min_samples_split': {'type': 'int', 'range': [2, 10], 'default': 2, 'description': 'Minimum samples required to split an internal node'},
        'min_samples_leaf': {'type': 'int', 'range': [1, 5], 'default': 1, 'description': 'Minimum samples required to be at a leaf node'},
        'max_features': {'type': 'categorical', 'options': ['sqrt', 'log2', None], 'default': None, 'description': 'Number of features to consider for best split'},
        'bootstrap': {'type': 'boolean', 'options': [True, False], 'default': True, 'description': 'Whether to use bootstrapped samples'},
        'criterion': {'type': 'categorical', 'options': ['gini', 'entropy'], 'default': 'gini', 'description': 'Function to measure split quality'},
        'class_weight': {'type': 'categorical', 'options': [None, 'balanced', 'balanced_subsample'], 'default': None, 'description': 'Weights associated with classes'},
        'oob_score': {'type': 'boolean', 'options': [True, False], 'default': False, 'description': 'Whether to use out-of-bag samples'}
    },
    'lightgbm': {
        'n_estimators': {'type': 'int', 'range': [100, 2000], 'default': 100, 'description': 'Number of boosting rounds'},
        'learning_rate': {'type': 'float', 'range': [0.01, 0.3], 'default': 0.1, 'description': 'Learning rate'},
        'num_leaves': {'type': 'int', 'range': [31, 256], 'default': 31, 'description': 'Maximum number of leaves in each tree'},
        'max_depth': {'type': 'int', 'range': [-1, 15], 'default': -1, 'description': 'Maximum depth of each tree'},
        'min_child_samples': {'type': 'int', 'range': [10, 100], 'default': 20, 'description': 'Minimum data points in a leaf'},
        'subsample': {'type': 'float', 'range': [0.5, 1.0], 'default': 1.0, 'description': 'Fraction of training data for each tree'},
        'colsample_bytree': {'type': 'float', 'range': [0.5, 1.0], 'default': 1.0, 'description': 'Fraction of features for each tree'},
        'lambda_l1': {'type': 'float', 'range': [0, 10], 'default': 0.0, 'description': 'L1 regularization'},
        'lambda_l2': {'type': 'float', 'range': [0, 10], 'default': 0.0, 'description': 'L2 regularization'},
        'objective': {'type': 'categorical', 'options': ['binary'], 'default': 'binary', 'description': 'Loss function'},
        'scale_pos_weight': {'type': 'int', 'range': [1, 100], 'default': 1, 'description': 'Weight balancing'}
    },
    'svm': {
        'C': {'type': 'float', 'range': [0.01, 100], 'default': 1.0, 'description': 'Regularization parameter'},
        'kernel': {'type': 'categorical', 'options': ['linear', 'poly', 'rbf', 'sigmoid'], 'default': 'rbf', 'description': 'Kernel type'},
        'gamma': {'type': 'categorical', 'options': ['scale', 'auto', 'float'], 'default': 'scale', 'description': 'Kernel coefficient'},
        'degree': {'type': 'int', 'range': [2, 5], 'default': 3, 'description': 'Polynomial kernel degree'},
        'coef0': {'type': 'float', 'range': [0, 10], 'default': 0.0, 'description': 'Independent term in kernel function'},
        'shrinking': {'type': 'boolean', 'options': [True, False], 'default': True, 'description': 'Whether to use shrinking heuristic'},
        'tol': {'type': 'float', 'range': [1e-4, 1e-2], 'default': 1e-3, 'description': 'Tolerance for stopping criteria'},
        'max_iter': {'type': 'int', 'range': [-1, 1000], 'default': -1, 'description': 'Maximum iterations'}
    },
    'gbm': {
        'n_estimators': {'type': 'int', 'range': [100, 1000], 'default': 100, 'description': 'Number of boosting rounds'},
        'learning_rate': {'type': 'float', 'range': [0.01, 0.3], 'default': 0.1, 'description': 'Learning rate'},
        'max_depth': {'type': 'int', 'range': [3, 10], 'default': 3, 'description': 'Maximum depth of each tree'},
        'min_samples_split': {'type': 'int', 'range': [2, 10], 'default': 2, 'description': 'Minimum samples for split'},
        'min_samples_leaf': {'type': 'int', 'range': [1, 5], 'default': 1, 'description': 'Minimum samples at leaf'},
        'subsample': {'type': 'float', 'range': [0.5, 1.0], 'default': 1.0, 'description': 'Fraction of training data per tree'},
        'max_features': {'type': 'categorical', 'options': ['sqrt', 'log2', None], 'default': None, 'description': 'Features to consider for best split'},
        'loss': {'type': 'categorical', 'options': ['exponential', 'log_loss'], 'default': 'log_loss', 'description': 'Loss function'},
        'criterion': {'type': 'categorical', 'options': ['friedman_mse', 'squared_error'], 'default': 'squared_error', 'description': 'Split quality measure'},
        'min_impurity_decrease': {'type': 'float', 'range': [0, 0.1], 'default': 0.0, 'description': 'Minimum impurity decrease'},
        'warm_start': {'type': 'boolean', 'options': [True, False], 'default': False, 'description': 'Reuse previous solution'},
        'validation_fraction': {'type': 'float', 'range': [0.1, 0.3], 'default': 0.1, 'description': 'Validation data fraction'},
        'n_iter_no_change': {'type': 'int', 'range': [5, 20], 'default': 5, 'description': 'Early stopping iterations'},
        'tol': {'type': 'float', 'range': [1e-5, 1e-3], 'default': 1e-4, 'description': 'Tolerance for stopping'}
    },
    'logistic_regression': {
        'penalty': {'type': 'categorical', 'options': ['l1', 'l2', 'elasticnet', 'none'], 'default': 'l2', 'description': 'Regularization type'},
        'C': {'type': 'float', 'range': [0.001, 100], 'default': 1.0, 'description': 'Inverse regularization strength'},
        'solver': {'type': 'categorical', 'options': ['lbfgs', 'liblinear', 'saga', 'newton-cg'], 'default': 'saga', 'description': 'Optimization algorithm'},
        'max_iter': {'type': 'int', 'range': [50, 1000], 'default': 100, 'description': 'Maximum iterations'},
        'tol': {'type': 'float', 'range': [1e-5, 1e-3], 'default': 1e-4, 'description': 'Tolerance for stopping'},
        'fit_intercept': {'type': 'boolean', 'options': [True, False], 'default': True, 'description': 'Include intercept'},
        'class_weight': {'type': 'categorical', 'options': [None, 'balanced'], 'default': None, 'description': 'Class weights'},
        'multi_class': {'type': 'categorical', 'options': ['auto', 'ovr', 'multinomial'], 'default': 'auto', 'description': 'Multi-class strategy'},
        'l1_ratio': {'type': 'float', 'range': [0, 1], 'default': None, 'description': 'Elastic net mixing parameter (only used if penalty is elasticnet)'}
    },
    'catboost': {
        'iterations': {'type': 'int', 'range': [100, 1000], 'default': 100, 'description': 'Number of boosting rounds'},
        'learning_rate': {'type': 'float', 'range': [0.01, 0.3], 'default': 0.03, 'description': 'Learning rate'},
        'depth': {'type': 'int', 'range': [3, 10], 'default': 6, 'description': 'Tree depth'},
        'l2_leaf_reg': {'type': 'float', 'range': [1, 10], 'default': 3.0, 'description': 'L2 regularization'},
        'border_count': {'type': 'int', 'range': [32, 255], 'default': 254, 'description': 'Number of splits'},
        'bootstrap_type': {'type': 'categorical', 'options': ['Bayesian', 'Bernoulli', 'No', 'Poisson'], 'default': 'Bayesian', 'description': 'Bootstrapping type'},
        'bagging_temperature': {'type': 'float', 'range': [0, 10], 'default': 1.0, 'description': 'Bayesian bootstrap temperature'},
        'random_strength': {'type': 'float', 'range': [0, 10], 'default': 1.0, 'description': 'Random split weights'},
        'early_stopping_rounds': {'type': 'int', 'range': [10, 100], 'default': 10, 'description': 'Early stopping rounds'}
    },
    'lstm': {
        'sequence_length': {'type': 'int', 'range': [2, 50], 'default': 2, 'description': 'Length of input sequence'},
        'layers': {'type': 'array', 'options': [[32, 32], [64, 64], [128, 128]], 'default': [64, 64], 'description': 'Hidden layer sizes'},
        'dropout': {'type': 'array', 'options': [[0.1, 0.1], [0.2, 0.2], [0.3, 0.3]], 'default': [0.2, 0.2], 'description': 'Dropout rates'},
        'recurrent_dropout': {'type': 'array', 'options': [[0, 0]], 'default': [0, 0], 'description': 'Recurrent dropout'},
        'output_units': {'type': 'int', 'range': [1, 1], 'default': 1, 'description': 'Output layer size'},
        'output_activation': {'type': 'categorical', 'options': ['sigmoid'], 'default': 'sigmoid', 'description': 'Output activation'},
        'optimizer': {'type': 'categorical', 'options': ['adam', 'rmsprop', 'sgd'], 'default': 'adam', 'description': 'Optimizer algorithm'},
        'loss': {'type': 'categorical', 'options': ['binary_crossentropy'], 'default': 'binary_crossentropy', 'description': 'Loss function'},
        'epochs': {'type': 'int', 'range': [10, 100], 'default': 30, 'description': 'Training epochs'},
        'batch_size': {'type': 'int', 'range': [32, 1024], 'default': 64, 'description': 'Batch size'},
        'learning_rate': {'type': 'float', 'range': [0.001, 0.01], 'default': 0.001, 'description': 'Learning rate'},
        'lstm_activation': {'type': 'categorical', 'options': ['tanh', 'relu'], 'default': 'tanh', 'description': 'LSTM activation function'}
    },
    'dnn': {
        'layers': {'type': 'array', 'options': [[256, 128, 128], [128, 64,32], [256, 128, 64]], 'default': [256, 128, 64], 'description': 'Hidden layer sizes'},
        'dropout': {'type': 'float', 'range': [0.0, 0.5], 'default': 0.2, 'description': 'Dropout rate applied to each hidden layer'},
        'output_units': {'type': 'int', 'range': [1, 1], 'default': 1, 'description': 'Output layer size'},
        'output_activation': {'type': 'categorical', 'options': ['sigmoid'], 'default': 'sigmoid', 'description': 'Output activation for predictions'},
        'optimizer': {'type': 'categorical', 'options': ['adam', 'rmsprop', 'sgd'], 'default': 'adam', 'description': 'Optimizer algorithm'},
        'loss': {'type': 'categorical', 'options': ['binary_crossentropy'], 'default': 'binary_crossentropy', 'description': 'Loss function'},
        'epochs': {'type': 'int', 'range': [5, 200], 'default': 30, 'description': 'Training epochs'},
        'batch_size': {'type': 'int', 'range': [8, 1024], 'default': 64, 'description': 'Training batch size'},
        'learning_rate': {'type': 'float', 'range': [0.0001, 0.01], 'default': 0.001, 'description': 'Learning rate'},
    },
    'knn':{
        'n_neighbors': {'type': 'int', 'range': [1, 50], 'default': 5, 'description': 'Number of neighbors to use for classification'},
        'weights': {'type': 'categorical', 'options': ['uniform', 'distance'], 'default': 'uniform', 'description': 'Weight function used in prediction'},
        'algorithm': {'type': 'categorical', 'options': ['auto', 'ball_tree', 'kd_tree', 'brute'], 'default': 'auto', 'description': 'Algorithm used to compute nearest neighbors'},
        'leaf_size': {'type': 'int', 'range': [10, 100], 'default': 30, 'description': 'Leaf size passed to BallTree or KDTree'},
        'p': {'type': 'int', 'range': [1, 5], 'default': 2, 'description': 'Power parameter for the Minkowski metric (2 = Euclidean)'},
        'metric': {'type': 'categorical', 'options': ['minkowski', 'euclidean', 'manhattan', 'chebyshev'], 'default': 'minkowski', 'description': 'Distance metric to use for the tree'},
        'metric_params': {'type': 'categorical', 'options': [None], 'default': None, 'description': 'Additional keyword arguments for the metric function'},
        'n_jobs': {'type': 'int', 'range': [-1, 8], 'default': -1, 'description': 'Number of parallel jobs to run (-1 means all cores)'}
    },
    'ann':{
        'hidden_layer_sizes': {'type': 'array', 'options': [[64, 32], [128, 64], [128, 64, 32], [256, 128]], 'default': [128, 64], 'description': 'Number of neurons per hidden layer'},
        'activation': {'type': 'categorical', 'options': ['relu', 'tanh', 'logistic'], 'default': 'relu', 'description': 'Activation function for hidden layers'},
        'solver': {'type': 'categorical', 'options': ['adam', 'sgd', 'lbfgs'], 'default': 'adam', 'description': 'Weight optimization algorithm'},
        'alpha': {'type': 'float', 'range': [1e-5, 1e-1], 'default': 0.0001, 'description': 'L2 regularization term'},
        'learning_rate': {'type': 'categorical', 'options': ['constant', 'invscaling', 'adaptive'], 'default': 'adaptive', 'description': 'Learning rate schedule for weight updates'},
        'learning_rate_init': {'type': 'float', 'range': [1e-4, 1e-1], 'default': 0.001, 'description': 'Initial learning rate'},
        'max_iter': {'type': 'int', 'range': [100, 500], 'default': 200, 'description': 'Maximum number of training iterations'},
        'batch_size': {'type': 'categorical', 'options': ['auto', 32, 64, 128, 256], 'default': 'auto', 'description': 'Size of minibatches for stochastic optimizers'},
        'early_stopping': {'type': 'boolean', 'options': [True, False], 'default': True, 'description': 'Use a validation score to terminate training early'},
        'validation_fraction': {'type': 'float', 'range': [0.1, 0.3], 'default': 0.1, 'description': 'Proportion of training data for validation when early stopping is enabled'},
        'shuffle': {'type': 'boolean', 'options': [True, False], 'default': True, 'description': 'Whether to shuffle samples in each iteration'}
    },

    'cnn': {
        'filters': {'type': 'array', 'options': [[16, 32], [32, 64], [64, 128]], 'default': [32, 64], 'description': 'Filters per conv layer'},
        'kernel_size': {'type': 'int', 'range': [1, 7], 'default': 3, 'description': 'Kernel size for Conv1D layers'},
        'conv_activation': {'type': 'categorical', 'options': ['relu', 'tanh'], 'default': 'relu', 'description': 'Activation for conv layers'},
        'pooling': {'type': 'categorical', 'options': ['max', 'avg', 'none'], 'default': 'max', 'description': 'Pooling type after conv blocks'},
        'dense_layers': {'type': 'array', 'options': [[32], [64], [64, 32]], 'default': [64], 'description': 'Dense layer configuration after conv blocks'},
        'dropout': {'type': 'float', 'range': [0.0, 0.5], 'default': 0.2, 'description': 'Dropout rate applied after dense layers'},
        'output_units': {'type': 'int', 'range': [1, 1], 'default': 1, 'description': 'Output units'},
        'output_activation': {'type': 'categorical', 'options': ['sigmoid'], 'default': 'sigmoid', 'description': 'Output activation'},
        'optimizer': {'type': 'categorical', 'options': ['adam', 'rmsprop', 'sgd'], 'default': 'adam', 'description': 'Optimizer algorithm'},
        'loss': {'type': 'categorical', 'options': ['binary_crossentropy'], 'default': 'binary_crossentropy', 'description': 'Loss function'},
        'epochs': {'type': 'int', 'range': [5, 200], 'default': 30, 'description': 'Training epochs'},
        'batch_size': {'type': 'int', 'range': [8, 1024], 'default': 64, 'description': 'Training batch size'},
        'learning_rate': {'type': 'float', 'range': [0.0001, 0.01], 'default': 0.001, 'description': 'Learning rate'},
    },
    'rnn': {
        'sequence_length': {'type': 'int', 'range': [2, 50], 'default': 2, 'description': 'Length of input sequence'},
        'layers': {'type': 'array', 'options': [[64,64], [64, 32], [128, 64]], 'default': [64, 64], 'description': 'Hidden RNN layer sizes'},
        'dropout': {'type': 'array', 'options': [[0.0], [0.1, 0.1], [0.2, 0.2]], 'default': [0.2, 0.2], 'description': 'Dropout rates for RNN layers'},
        'recurrent_dropout': {'type': 'array', 'options': [[0.0], [0.0, 0.0]], 'default': [0.0, 0.0], 'description': 'Recurrent dropout for RNN cells'},
        'output_units': {'type': 'int', 'range': [1, 1], 'default': 1, 'description': 'Output layer size'},
        'output_activation': {'type': 'categorical', 'options': ['sigmoid'], 'default': 'sigmoid', 'description': 'Output activation'},
        'optimizer': {'type': 'categorical', 'options': ['adam', 'rmsprop', 'sgd'], 'default': 'adam', 'description': 'Optimizer algorithm'},
        'loss': {'type': 'categorical', 'options': ['binary_crossentropy'], 'default': 'binary_crossentropy', 'description': 'Loss function'},
        'epochs': {'type': 'int', 'range': [10, 100], 'default': 30, 'description': 'Training epochs'},
        'batch_size': {'type': 'int', 'range': [32, 1024], 'default': 64, 'description': 'Batch size'},
        'learning_rate': {'type': 'float', 'range': [0.001, 0.01], 'default': 0.001, 'description': 'Learning rate'},
        'rnn_activation': {'type': 'categorical', 'options': ['tanh', 'relu'], 'default': 'tanh', 'description': 'RNN activation function'}
    },

}

@router.get("/api/v2/models/hyperparameter-ranges")
async def get_all_hyperparameter_ranges():
    return {
        "status": "success",
        "message": "All model hyperparameter ranges retrieved successfully.",
        "data": hyperparameter_ranges
    }