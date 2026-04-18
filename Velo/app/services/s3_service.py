"""
S3 Service for managing large data files in recipe history system.
Handles upload, download, and deletion of large data files stored in S3.
"""

import json
import boto3
from datetime import datetime
from typing import Dict, Any, Optional, List
from botocore.exceptions import ClientError, NoCredentialsError
import logging
from ..config import settings

logger = logging.getLogger(__name__)

class S3Service:
    """Service for managing S3 operations for large data files"""
    
    def __init__(self):
        """Initialize S3 client with credentials from settings"""
        try:
            self.s3_client = boto3.client(
                's3',
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                region_name=settings.AWS_REGION
            )
            self.bucket_name = settings.S3_BUCKET_NAME
        except NoCredentialsError:
            logger.error("AWS credentials not found")
            raise
        except Exception as e:
            logger.error(f"Failed to initialize S3 client: {e}")
            raise
    
    def _generate_s3_key(self, recipe_id: str, timestamp: str, field_name: str) -> str:
        """
        Generate S3 key for large data files.
        Format: {recipe_id}/{timestamp}/{field_name}.json
        """
        return f"{recipe_id}/{timestamp}/{field_name}.json"
    
    def _generate_s3_url(self, s3_key: str) -> str:
        """
        Generate full S3 URL with base URL.
        Format: https://velo-recipes.s3.us-east-1.amazonaws.com/{s3_key}
        """
        return f"https://velo-recipes.s3.us-east-1.amazonaws.com/{s3_key}"
    
    def _get_timestamp_string(self, timestamp: Optional[datetime] = None) -> str:
        """Get timestamp string for folder naming"""
        if timestamp is None:
            timestamp = datetime.utcnow()
        return timestamp.strftime("%Y%m%d_%H%M%S")
    
    async def upload_large_data(
        self, 
        recipe_id: str, 
        data: Dict[str, Any], 
        field_name: str,
        timestamp: Optional[datetime] = None
    ) -> str:
        """
        Upload large data to S3 and return the S3 key.
        
        Args:
            recipe_id: ID of the recipe
            data: Data to upload (will be serialized to JSON)
            field_name: Name of the field (e.g., 'is_wf_pred_bt', 'equity_curve')
            timestamp: Optional timestamp for folder naming
            
        Returns:
            S3 key for the uploaded file
        """
        try:
            timestamp_str = self._get_timestamp_string(timestamp)
            s3_key = self._generate_s3_key(recipe_id, timestamp_str, field_name)
            
            # Serialize data to JSON
            json_data = json.dumps(data, default=str, ensure_ascii=False)
            
            # Upload to S3
            self.s3_client.put_object(
                Bucket=self.bucket_name,
                Key=s3_key,
                Body=json_data.encode('utf-8'),
                ContentType='application/json',
                Metadata={
                    'recipe_id': recipe_id,
                    'field_name': field_name,
                    'uploaded_at': timestamp_str
                }
            )
            
            logger.info(f"Successfully uploaded {field_name} for recipe {recipe_id} to S3: {s3_key}")
            # Return full S3 URL instead of just the key
            return self._generate_s3_url(s3_key)
            
        except ClientError as e:
            logger.error(f"Failed to upload {field_name} for recipe {recipe_id}: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error uploading {field_name} for recipe {recipe_id}: {e}")
            raise
    
    async def download_large_data(self, s3_key_or_url: str) -> Optional[Dict[str, Any]]:
        """
        Download large data from S3.
        
        Args:
            s3_key_or_url: S3 key or full URL of the file to download
            
        Returns:
            Deserialized data or None if not found
        """
        try:
            # Extract S3 key from URL if it's a full URL
            if s3_key_or_url.startswith('https://'):
                s3_key = s3_key_or_url.replace('https://velo-recipes.s3.us-east-1.amazonaws.com/', '')
            else:
                s3_key = s3_key_or_url
                
            response = self.s3_client.get_object(
                Bucket=self.bucket_name,
                Key=s3_key
            )
            
            json_data = response['Body'].read().decode('utf-8')
            data = json.loads(json_data)
            
            logger.info(f"Successfully downloaded data from S3: {s3_key}")
            return data
            
        except ClientError as e:
            if e.response['Error']['Code'] == 'NoSuchKey':
                logger.warning(f"File not found in S3: {s3_key}")
                return None
            logger.error(f"Failed to download from S3: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error downloading from S3: {e}")
            raise
    
    async def delete_large_data(self, s3_key: str) -> bool:
        """
        Delete large data from S3.
        
        Args:
            s3_key: S3 key of the file to delete
            
        Returns:
            True if successful, False otherwise
        """
        try:
            self.s3_client.delete_object(
                Bucket=self.bucket_name,
                Key=s3_key
            )
            
            logger.info(f"Successfully deleted file from S3: {s3_key}")
            return True
            
        except ClientError as e:
            logger.error(f"Failed to delete from S3: {e}")
            return False
        except Exception as e:
            logger.error(f"Unexpected error deleting from S3: {e}")
            return False
    
    async def upload_recipe_large_data(
        self, 
        recipe_id: str, 
        is_wf_pred_bt: Optional[Dict[str, Any]] = None,
        os_wf_pred_bt: Optional[Dict[str, Any]] = None,
        timestamp: Optional[datetime] = None
    ) -> Dict[str, Optional[str]]:
        """
        Upload recipe large data fields to S3.
        
        Args:
            recipe_id: ID of the recipe
            is_wf_pred_bt: In-sample walk-forward prediction backtest data
            os_wf_pred_bt: Out-of-sample walk-forward prediction backtest data
            timestamp: Optional timestamp for folder naming
            
        Returns:
            Dictionary with S3 keys for uploaded fields
        """
        result = {
            'is_wf_pred_bt': None,
            'os_wf_pred_bt': None
        }
        
        if is_wf_pred_bt:
            result['is_wf_pred_bt'] = await self.upload_large_data(
                recipe_id, is_wf_pred_bt, 'is_wf_pred_bt', timestamp
            )
        
        if os_wf_pred_bt:
            result['os_wf_pred_bt'] = await self.upload_large_data(
                recipe_id, os_wf_pred_bt, 'os_wf_pred_bt', timestamp
            )
        
        return result
    
    async def upload_backtest_large_data(
        self, 
        recipe_id: str, 
        equity_curve: Optional[Dict[str, Any]] = None,
        return_scatter: Optional[Dict[str, Any]] = None,
        binned_return: Optional[Dict[str, Any]] = None,
        timestamp: Optional[datetime] = None
    ) -> Dict[str, Optional[str]]:
        """
        Upload backtest large data fields to S3.
        
        Args:
            recipe_id: ID of the recipe
            equity_curve: Equity curve data
            return_scatter: Return scatter plot data
            binned_return: Binned return data
            timestamp: Optional timestamp for folder naming
            
        Returns:
            Dictionary with S3 keys for uploaded fields
        """
        result = {
            'equity_curve': None,
            'return_scatter': None,
            'binned_return': None
        }
        
        if equity_curve:
            result['equity_curve'] = await self.upload_large_data(
                recipe_id, equity_curve, 'equity_curve', timestamp
            )
        
        if return_scatter:
            result['return_scatter'] = await self.upload_large_data(
                recipe_id, return_scatter, 'return_scatter', timestamp
            )
        
        if binned_return:
            result['binned_return'] = await self.upload_large_data(
                recipe_id, binned_return, 'binned_return', timestamp
            )
        
        return result
    
    async def download_recipe_large_data(
        self, 
        is_wf_pred_bt: Optional[str] = None,
        os_wf_pred_bt: Optional[str] = None
    ) -> Dict[str, Optional[Dict[str, Any]]]:
        """
        Download recipe large data from S3.
        
        Args:
            is_wf_pred_bt: S3 key for is_wf_pred_bt data
            os_wf_pred_bt: S3 key for os_wf_pred_bt data
            
        Returns:
            Dictionary with downloaded data
        """
        result = {
            'is_wf_pred_bt': None,
            'os_wf_pred_bt': None
        }
        
        if is_wf_pred_bt:
            result['is_wf_pred_bt'] = await self.download_large_data(is_wf_pred_bt)
        
        if os_wf_pred_bt:
            result['os_wf_pred_bt'] = await self.download_large_data(os_wf_pred_bt)
        
        return result
    
    async def download_backtest_large_data(
        self, 
        equity_curve: Optional[str] = None,
        return_scatter: Optional[str] = None,
        binned_return: Optional[str] = None
    ) -> Dict[str, Optional[Dict[str, Any]]]:
        """
        Download backtest large data from S3.
        
        Args:
            equity_curve: S3 key for equity curve data
            return_scatter: S3 key for return scatter data
            binned_return: S3 key for binned return data
            
        Returns:
            Dictionary with downloaded data
        """
        result = {
            'equity_curve': None,
            'return_scatter': None,
            'binned_return': None
        }
        
        if equity_curve:
            result['equity_curve'] = await self.download_large_data(equity_curve)
        
        if return_scatter:
            result['return_scatter'] = await self.download_large_data(return_scatter)
        
        if binned_return:
            result['binned_return'] = await self.download_large_data(binned_return)
        
        return result
    
    async def cleanup_old_versions(self, recipe_id: str, keep_versions: int = 10) -> bool:
        """
        Clean up old versions of large data files, keeping only the most recent versions.
        
        Args:
            recipe_id: ID of the recipe
            keep_versions: Number of recent versions to keep
            
        Returns:
            True if successful, False otherwise
        """
        try:
            # List all objects with the recipe_id prefix
            response = self.s3_client.list_objects_v2(
                Bucket=self.bucket_name,
                Prefix=f"{recipe_id}/"
            )
            
            if 'Contents' not in response:
                return True
            
            # Group by timestamp and sort
            versions = {}
            for obj in response['Contents']:
                key_parts = obj['Key'].split('/')
                if len(key_parts) >= 2:
                    timestamp = key_parts[1]
                    if timestamp not in versions:
                        versions[timestamp] = []
                    versions[timestamp].append(obj['Key'])
            
            # Sort timestamps and get versions to delete
            sorted_timestamps = sorted(versions.keys(), reverse=True)
            versions_to_delete = sorted_timestamps[keep_versions:]
            
            # Delete old versions
            for timestamp in versions_to_delete:
                for key in versions[timestamp]:
                    await self.delete_large_data(key)
            
            logger.info(f"Cleaned up {len(versions_to_delete)} old versions for recipe {recipe_id}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to cleanup old versions for recipe {recipe_id}: {e}")
            return False


# Global instance
s3_service = S3Service()
