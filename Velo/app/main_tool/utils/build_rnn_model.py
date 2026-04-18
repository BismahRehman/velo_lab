from keras.models import Sequential
from keras.layers import SimpleRNN, Dense, Dropout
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


def build_rnn_model(timesteps, input_dim, layers, dropout, recurrent_dropout, output_units,
                    output_activation, optimizer, loss, learning_rate, rnn_activation):
    model = Sequential()

    for i in range(len(layers)):
        return_sequences = i < len(layers) - 1
        units = layers[i]
        if i == 0:
            model.add(SimpleRNN(
                units,
                activation=rnn_activation,
                return_sequences=return_sequences,
                input_shape=(timesteps, input_dim),
                dropout=(dropout[i] if i < len(dropout) else 0.0),
                recurrent_dropout=(recurrent_dropout[i] if i < len(recurrent_dropout) else 0.0)
            ))
        else:
            model.add(SimpleRNN(
                units,
                activation=rnn_activation,
                return_sequences=return_sequences,
                dropout=(dropout[i] if i < len(dropout) else 0.0),
                recurrent_dropout=(recurrent_dropout[i] if i < len(recurrent_dropout) else 0.0)
            ))

    # Add dropout before final layer if provided
    try:
        final_dropout = dropout[-1]
    except Exception:
        final_dropout = None
    if final_dropout:
        model.add(Dropout(final_dropout))

    model.add(Dense(output_units, activation=output_activation, dtype='float32'))

    if optimizer == 'adam':
        optimizer_instance = Adam(learning_rate=learning_rate)
    elif optimizer == 'rmsprop' or optimizer == 'rms':
        from keras.optimizers import RMSprop

        optimizer_instance = RMSprop(learning_rate=learning_rate)
    elif optimizer == 'sgd':
        from keras.optimizers import SGD

        optimizer_instance = SGD(learning_rate=learning_rate)
    else:
        raise ValueError(f"Unsupported optimizer: {optimizer}")

    model.compile(optimizer=optimizer_instance, loss=loss, metrics=['accuracy'])
    return model
