from keras.models import Sequential
from keras.layers import Dense, Dropout
from keras.optimizers import Adam
import tensorflow as tf
from tensorflow.keras.mixed_precision import Policy, set_global_policy

# Ensure deterministic results
tf.random.set_seed(42)
try:
    tf.config.experimental.enable_op_determinism()
except Exception:
    pass

# Use mixed precision if available
try:
    policy = Policy('mixed_float16')
    set_global_policy(policy)
except Exception:
    pass


def build_dnn_model(input_dim, layers, dropout, output_units, output_activation, optimizer, loss, learning_rate):
    model = Sequential()

    # Add hidden dense layers
    for i, units in enumerate(layers):
        if i == 0:
            model.add(Dense(units, activation='relu', input_shape=(input_dim,)))
        else:
            model.add(Dense(units, activation='relu'))

        # Add dropout if provided
        try:
            d = dropout[i]
        except Exception:
            d = None
        if d:
            model.add(Dropout(d))

    # Output layer
    model.add(Dense(output_units, activation=output_activation, dtype='float32'))

    # Optimizer
    if optimizer == 'adam':
        opt = Adam(learning_rate=learning_rate)
    elif optimizer == 'rmsprop':
        from keras.optimizers import RMSprop

        opt = RMSprop(learning_rate=learning_rate)
    elif optimizer == 'sgd':
        from keras.optimizers import SGD

        opt = SGD(learning_rate=learning_rate)
    else:
        raise ValueError(f"Unsupported optimizer: {optimizer}")

    model.compile(optimizer=opt, loss=loss, metrics=['accuracy'])
    return model
