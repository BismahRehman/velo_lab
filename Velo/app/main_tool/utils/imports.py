# Google Colab & Google API Tools
from google.colab import auth
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from googleapiclient.discovery import build

# System & Environment Utilities
import subprocess

# Time & Date Handling
import time
from datetime import datetime

# Data Manipulation & Numerical Computation
import numpy as np
import pandas as pd
import random

# Data Visualization & Interaction
import matplotlib.pyplot as plt
from matplotlib.cm import tab10
import plotly.express as px
import ipywidgets as widgets
from IPython.display import display
from tqdm import tqdm

# Financial Data & Technical Analysis
import yfinance as yf
import pandas_ta as ta

# Machine Learning (Traditional ML & Preprocessing)
from sklearn.preprocessing import MinMaxScaler, StandardScaler, MaxAbsScaler, RobustScaler, Normalizer
from sklearn.decomposition import PCA, KernelPCA
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
from sklearn.svm import SVC
from sklearn.linear_model import LogisticRegression
from sklearn.neighbors import KNeighborsClassifier
from sklearn.neural_network import MLPClassifier
import xgboost as xgb
from xgboost import XGBClassifier
import lightgbm as lgb
from lightgbm import LGBMClassifier
from catboost import CatBoostClassifier
from sklearn.metrics import roc_auc_score

# Deep Learning (Keras & TensorFlow)
from keras.models import Sequential
from keras.layers import LSTM, Dense, Dropout
from keras.optimizers import Adam
import tensorflow as tf
from tensorflow.keras.mixed_precision import Policy, set_global_policy
from keras.layers import SimpleRNN
from keras.layers import Conv1D, GlobalMaxPooling1D, GlobalAveragePooling1D, Flatten

# Model Explainability
import shap

# Miscellaneous
import warnings