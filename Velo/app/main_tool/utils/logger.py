import logging
import json
from datetime import datetime
from logging.handlers import RotatingFileHandler
import os
from typing import Dict, Any
import traceback
from fastapi import Request

class CustomJSONFormatter(logging.Formatter):
    def format(self, record):
        # Find the actual caller
        current_frame = logging.currentframe()
        caller_frame = current_frame
        found = False
        
        while caller_frame:
            filename = caller_frame.f_code.co_filename
            if not any(name in filename for name in ['logging', 'logger.py', 'handlers.py', '__init__.py']):
                found = True
                break
            caller_frame = caller_frame.f_back
            
        log_record = {
            'timestamp': datetime.utcnow().isoformat(),
            'level': record.levelname,
            'message': record.getMessage(),
            'module': os.path.splitext(os.path.basename(filename))[0] if found else record.module,
            'function': caller_frame.f_code.co_name if found else record.funcName,
            'line': caller_frame.f_lineno if found else record.lineno,
            'file': os.path.basename(filename) if found else record.filename
        }
        
        # Add exception info if present
        if record.exc_info:
            log_record['exception'] = {
                'type': str(record.exc_info[0].__name__),
                'message': str(record.exc_info[1]),
                'traceback': traceback.format_exception(*record.exc_info)
            }
        
        # Add extra fields if they exist
        if hasattr(record, 'user_id'):
            log_record['user_id'] = record.user_id
        if hasattr(record, 'path'):
            log_record['path'] = record.path
        if hasattr(record, 'method'):
            log_record['method'] = record.method
            
        return json.dumps(log_record)

class Logger:
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialize_logger()
        return cls._instance
    
    def _initialize_logger(self):
        self.logger = logging.getLogger('velo')
        self.logger.setLevel(logging.DEBUG)
        
        # Create logs directory if it doesn't exist
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        log_dir = os.path.join(base_dir, 'logs')
        if not os.path.exists(log_dir):
            os.makedirs(log_dir)
        
        # File handler for all logs
        all_handler = RotatingFileHandler(
            os.path.join(log_dir, 'velo.log'),
            maxBytes=10*1024*1024,  # 10MB
            backupCount=5,
            encoding='utf-8'
        )
        all_handler.setLevel(logging.DEBUG)
        
        # File handler for errors only
        error_handler = RotatingFileHandler(
            os.path.join(log_dir, 'error.log'),
            maxBytes=10*1024*1024,  # 10MB
            backupCount=5,
            encoding='utf-8'
        )
        error_handler.setLevel(logging.ERROR)
        
        # Console handler
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        
        # Set formatter
        formatter = CustomJSONFormatter()
        all_handler.setFormatter(formatter)
        error_handler.setFormatter(formatter)
        console_handler.setFormatter(formatter)
        
        # Add handlers
        self.logger.addHandler(all_handler)
        self.logger.addHandler(error_handler)
        self.logger.addHandler(console_handler)
    
    async def log_request(self, request: Request, user_id: str = None):
        extra = {
            'path': request.url.path,
            'method': request.method,
            'user_id': user_id
        }
        self.logger.info("Request received", extra=extra)
    
    def info(self, message: str, extra: Dict[str, Any] = None):
        self.logger.info(message, extra=extra)
    
    def error(self, message: str, exc_info=None, extra: Dict[str, Any] = None):
        self.logger.error(message, exc_info=exc_info, extra=extra)
    
    def warning(self, message: str, extra: Dict[str, Any] = None):
        self.logger.warning(message, extra=extra)
    
    def debug(self, message: str, extra: Dict[str, Any] = None):
        self.logger.debug(message, extra=extra)
    
    def critical(self, message: str, exc_info=None, extra: Dict[str, Any] = None):
        self.logger.critical(message, exc_info=exc_info, extra=extra)

# Global logger instance
logger = Logger()