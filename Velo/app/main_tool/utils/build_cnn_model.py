from keras.models import Sequential
from keras.layers import Conv1D, GlobalMaxPooling1D, GlobalAveragePooling1D, Flatten, Dense, Dropout
from keras.optimizers import Adam
import tensorflow as tf
from tensorflow.keras.mixed_precision import Policy, set_global_policy

# Repro
tf.random.set_seed(42)
try:
    tf.config.experimental.enable_op_determinism()
except Exception:
    pass

# Try mixed precision when available
try:
    policy = Policy('mixed_float16')
    set_global_policy(policy)
except Exception:
    pass


def build_cnn_model(input_length, input_channels, filters, kernel_size, conv_activation,
                    pooling, dense_layers, dropout, output_units, output_activation,
                    optimizer, loss, learning_rate):
    """
    Build a simple 1D CNN. Inputs are expected in shape (samples, input_length, input_channels).
    - filters: list of ints, number of filters per Conv1D layer
    - kernel_size: int
    - pooling: 'max', 'avg', or 'none'
    - dense_layers: list of ints for dense layers after convolution
    - dropout: list or single float applied after dense layers
    """
    model = Sequential()

    for i, f in enumerate(filters):
        if i == 0:
            model.add(Conv1D(filters=f, kernel_size=kernel_size, activation=conv_activation,
                           padding='same', input_shape=(input_length, input_channels)))
        else:
            model.add(Conv1D(filters=f, kernel_size=kernel_size, activation=conv_activation,
                           padding='same'))

    if pooling == 'max':
        model.add(GlobalMaxPooling1D())
    elif pooling == 'avg':
        model.add(GlobalAveragePooling1D())
    else:
        model.add(Flatten())

    # Dense layers
    for j, units in enumerate(dense_layers):
        model.add(Dense(units, activation='relu'))
        try:
            d = dropout[j]
        except Exception:
            d = None
        if d:
            model.add(Dropout(d))

    model.add(Dense(output_units, activation=output_activation, dtype='float32'))

    if optimizer == 'adam':
        opt = Adam(learning_rate=learning_rate)
    else:
        from keras.optimizers import SGD

        opt = SGD(learning_rate=learning_rate)

    model.compile(optimizer=opt, loss=loss, metrics=['accuracy'])
    return model
