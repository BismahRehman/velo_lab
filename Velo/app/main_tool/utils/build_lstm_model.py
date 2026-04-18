from keras.models import Sequential
from keras.layers import LSTM, Dense, Dropout
from keras.optimizers import Adam
import tensorflow as tf
from tensorflow.keras.mixed_precision import Policy, set_global_policy

# Ensure deterministic results
tf.random.set_seed(42)
tf.config.experimental.enable_op_determinism()

# Enable mixed precision policy
policy = Policy('mixed_float16')
set_global_policy(policy)

def build_lstm_model(timesteps, input_dim, layers, dropout, recurrent_dropout, output_units,
                     output_activation, optimizer, loss, learning_rate, lstm_activation):

    model = Sequential()

    # Add LSTM layers
    for i in range(len(layers)):
        return_sequences = i < len(layers) - 1  # Only return sequences for all but last LSTM layer

        if i == 0:
            # First LSTM layer with input shape
            model.add(LSTM(
                layers[i],
                activation=lstm_activation,  # Use dynamic LSTM activation
                recurrent_activation='sigmoid',  # Required for CuDNN
                return_sequences=return_sequences,
                input_shape=(timesteps, input_dim),
                dropout=dropout[i]  # Ensure correct indexing
            ))
        else:
            # Subsequent LSTM layers
            model.add(LSTM(
                layers[i],
                activation=lstm_activation,  # Use dynamic LSTM activation
                recurrent_activation='sigmoid',
                return_sequences=return_sequences,
                dropout=dropout[i]
            ))

    # Add dropout before final layer to prevent overfitting
    model.add(Dropout(dropout[-1]))

    # Final output layer
    model.add(Dense(output_units, activation=output_activation, dtype='float32'))  # Ensure correct dtype

    # Compile model
    if optimizer == 'adam':
        optimizer_instance = Adam(learning_rate=learning_rate)
    else:
        raise ValueError(f"Unsupported optimizer: {optimizer}")

    model.compile(optimizer=optimizer_instance, loss=loss, metrics=['accuracy'])

    return model