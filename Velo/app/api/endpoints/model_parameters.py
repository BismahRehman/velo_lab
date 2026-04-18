from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from ...database.db import get_session

hyperparams = {
    'xgboost': {
        'n_estimators': 500,
        'learning_rate': 0.2,
        'max_depth': 5,
        'min_child_weight': 3,
        'subsample': 0.7,
        'colsample_bytree': 0.6,
        'gamma': 0.5,
        'reg_alpha': 1,
        'reg_lambda': 5,
        'scale_pos_weight': 3,
        'objective': 'binary:logistic',
        'max_bin': 256,
        'defaults': {
            'n_estimators': 100,
            'learning_rate': 0.3,
            'max_depth': 6,
            'min_child_weight': 1,
            'subsample': 1.0,
            'colsample_bytree': 1.0,
            'gamma': 0,
            'reg_alpha': 0,
            'reg_lambda': 1,
            'scale_pos_weight': 1,
            'objective': 'binary:logistic',
            'max_bin': 256
        }
    },
    'random_forest': {
        'n_estimators': 300,
        'max_depth': 10,
        'min_samples_split': 4,
        'min_samples_leaf': 2,
        'max_features': 'sqrt',
        'bootstrap': True,
        'criterion': 'gini',
        'class_weight': 'balanced',
        'oob_score': False,
        'defaults': {
            'n_estimators': 100,
            'max_depth': None,
            'min_samples_split': 2,
            'min_samples_leaf': 1,
            'max_features': None,
            'bootstrap': True,
            'criterion': 'gini',
            'class_weight': None,
            'oob_score': False
        }
    },
    'lightgbm': {
        'n_estimators': 700,
        'learning_rate': 0.1,
        'num_leaves': 100,
        'max_depth': 8,
        'min_child_samples': 20,
        'subsample': 0.7,
        'colsample_bytree': 0.6,
        'lambda_l1': 0.5,
        'lambda_l2': 5.0,
        'objective': 'binary',
        'scale_pos_weight': 3,
        'defaults': {
            'n_estimators': 100,
            'learning_rate': 0.1,
            'num_leaves': 31,
            'max_depth': -1,
            'min_child_samples': 20,
            'subsample': 1.0,
            'colsample_bytree': 1.0,
            'lambda_l1': 0,
            'lambda_l2': 0,
            'objective': 'binary',
            'scale_pos_weight': 1
        }
    },
    'svm': {
        'C': 5.0,
        'kernel': 'rbf',
        'gamma': 'scale',
        'degree': 3,
        'coef0': 0.0,
        'shrinking': True,
        'tol': 1e-3,
        'max_iter': -1,
        'defaults': {
            'C': 1.0,
            'kernel': 'rbf',
            'gamma': 'scale',
            'degree': 3,
            'coef0': 0.0,
            'shrinking': True,
            'tol': 1e-3,
            'max_iter': -1
        }
    },
    'gbm': {
        'n_estimators': 450,
        'learning_rate': 0.01,
        'max_depth': 3,
        'min_samples_split': 20,
        'min_samples_leaf': 1,
        'subsample': 1.0,
        'max_features': 'sqrt',
        'loss': 'exponential',
        'criterion': 'squared_error',
        'min_impurity_decrease': 0.0,
        'warm_start': False,
        'validation_fraction': 0.25,
        'n_iter_no_change': None,
        'tol': 1e-4,
        'defaults': {
            'n_estimators': 100,
            'learning_rate': 0.1,
            'max_depth': 3,
            'min_samples_split': 2,
            'min_samples_leaf': 1,
            'subsample': 1.0,
            'max_features': None,
            'loss': 'log_loss',
            'criterion': 'squared_error',
            'min_impurity_decrease': 0.0,
            'warm_start': False,
            'validation_fraction': 0.1,
            'n_iter_no_change': 5,
            'tol': 1e-4
        }
    },
    'logistic_regression': {
        'penalty': 'l2',
        'C': 1.0,
        'solver': 'saga',
        'max_iter': 100,
        'tol': 0.0001,
        'fit_intercept': True,
        'class_weight': None,
        'multi_class': 'auto',
        'l1_ratio': None,
        'defaults': {
            'penalty': 'l2',
            'C': 1.0,
            'solver': 'saga',
            'max_iter': 100,
            'tol': 0.0001,
            'fit_intercept': True,
            'class_weight': None,
            'multi_class': 'auto',
            'l1_ratio': None
        }
    },
    'catboost': {
        'iterations': 300,
        'learning_rate': 0.2,
        'depth': 5,
        'l2_leaf_reg': 5.0,
        'border_count': 128,
        'bootstrap_type': 'Bayesian',
        'bagging_temperature': 0.5,
        'random_strength': 0.5,
        'early_stopping_rounds': 50,
        'defaults': {
            'iterations': 100,
            'learning_rate': 0.03,
            'depth': 6,
            'l2_leaf_reg': 3.0,
            'border_count': 254,
            'bootstrap_type': 'Bayesian',
            'bagging_temperature': 1.0,
            'random_strength': 1.0,
            'early_stopping_rounds': 10
        }
    },
    'lstm': {
        'sequence_length': 2,
        'layers': [64, 64],
        'dropout': [0.2, 0.2],
        'recurrent_dropout': [0, 0],
        'output_units': 1,
        'output_activation': 'sigmoid',
        'optimizer': 'adam',
        'loss': 'binary_crossentropy',
        'epochs': 30,
        'batch_size': 512,
        'learning_rate': 0.005,
        'lstm_activation': 'tanh',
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
        'batch_size': 512,
        'learning_rate': 0.005,
        'rnn_activation': 'tanh',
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
        'learning_rate': 0.001,
        'defaults': {
            'layers': [256, 128, 64],
            'dropout': [0.2, 0.2],
            'output_units': 1,
            'output_activation': 'sigmoid',
            'optimizer': 'adam',
            'loss': 'binary_crossentropy',
            'epochs': 30,
            'batch_size': 64,
            'learning_rate': 0.001,
        }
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
        'learning_rate': 0.001,
        'defaults': {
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
            'learning_rate': 0.001,
        }
    },
    'knn': {
        'n_neighbors': 5,
        'weights': 'uniform',
        'algorithm': 'auto',
        'leaf_size': 30,
        'p': 2,
        'metric': 'minkowski',
        'metric_params': None,
        'n_jobs': -1,
        'defaults': {
            'n_neighbors': 5,
            'weights': 'uniform',
            'algorithm': 'auto',
            'leaf_size': 30,
            'p': 2,
            'metric': 'minkowski',
            'metric_params': None,
            'n_jobs': -1
        }
    },
    'ann': {
        'hidden_layer_sizes': [128, 64],
        'activation': 'relu',
        'solver': 'adam',
        'alpha': 0.0001,
        'learning_rate': 'adaptive',
        'learning_rate_init': 0.001,
        'max_iter': 200,
        'batch_size': 'auto',
        'early_stopping': True,
        'validation_fraction': 0.1,
        'shuffle': True,
        'defaults': {
            'hidden_layer_sizes': [128, 64],
            'activation': 'relu',
            'solver': 'adam',
            'alpha': 0.0001,
            'learning_rate': 'adaptive',
            'learning_rate_init': 0.001,
            'max_iter': 200,
            'batch_size': 'auto',
            'early_stopping': True,
            'validation_fraction': 0.1,
            'shuffle': True
        }
    }
}

router=APIRouter()

@router.get("/api/v2/models/{model_name}/hyperparameters")
async def get_model_hyperparameters(model_name: str):
    
    model_name = model_name.lower()
    if model_name not in hyperparams:
        raise HTTPException(status_code=404, detail={
            "status": "error",
            "message": "Model not found",
            "model_name": model_name
        })

    return {
        "status": "success",
        "message": f"Hyperparameters for model '{model_name}' retrieved successfully.",
        "data": {
            "model": model_name,
            "hyperparameters": hyperparams[model_name]
        }
    }