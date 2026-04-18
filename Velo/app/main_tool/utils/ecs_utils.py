import boto3
from typing import Optional, Dict, List, Tuple
import json
from .redis_client import get_redis_client

class ECSTaskManager:
    """
    Utility class to manage ECS tasks for recipe execution
    """
    
    @staticmethod
    def _get_redis_key(recipe_id: str) -> str:
        return f"ecs_task:{recipe_id}"
    
    @classmethod
    def track_ecs_task(cls, recipe_id: str, cluster: str, task_arn: str) -> None:
        """
        Track an ECS task for a recipe
        """
        task_info = {
            'cluster': cluster,
            'task_arn': task_arn,
            'status': 'RUNNING'
        }
        redis_client = get_redis_client()
        redis_client.set(
            name=cls._get_redis_key(recipe_id),
            value=json.dumps(task_info),
            ex=86400  # 24h TTL
        )
    
    @classmethod
    def get_ecs_task_info(cls, recipe_id: str) -> Optional[Dict]:
        """
        Get ECS task info for a recipe
        """
        redis_client = get_redis_client()
        data = redis_client.get(cls._get_redis_key(recipe_id))
        if data:
            return json.loads(data)
        return None
    
    @classmethod
    def stop_ecs_task(cls, recipe_id: str, region_name: str = 'us-east-1') -> bool:
        """
        Stop an ECS task for a recipe
        Returns True if task was found and stopped, False otherwise
        """
        task_info = cls.get_ecs_task_info(recipe_id)
        if not task_info:
            return False
            
        ecs_client = boto3.client('ecs', region_name=region_name)
        
        try:
            # Extract task ID from ARN
            task_arn = task_info['task_arn']
            task_id = task_arn.split('/')[-1]
            redis_client = get_redis_client()
            # Stop the task
            ecs_client.stop_task(
                cluster=task_info['cluster'],
                task=task_id,
                reason=f'Stopped by user for recipe {recipe_id}'
            )
            
            # Update status in Redis
            task_info['status'] = 'STOPPED'
            redis_client.set(
                name=cls._get_redis_key(recipe_id),
                value=json.dumps(task_info),
                ex=3600  # 1h TTL after stopping
            )
            
            return True
            
        except Exception as e:
            # If task is already stopped or doesn't exist, clean up
            if 'ClusterNotFoundException' in str(e) or 'TaskNotFoundException' in str(e):
                redis_client = get_redis_client()
                redis_client.delete(cls._get_redis_key(recipe_id))
            return False
    
    @classmethod
    def cleanup_ecs_task(cls, recipe_id: str) -> None:
        """
        Clean up ECS task tracking for a recipe
        """
        redis_client = get_redis_client()
        redis_client.delete(cls._get_redis_key(recipe_id))
        
    @staticmethod
    def get_ecs_task_definition(required_credits: int, split_type: str = None) -> Tuple[str, str]:
        """
        Determine the appropriate ECS task definition based on required credits.

        Args:
            required_credits: The number of credits required for the task
            split_type: The validation split type ('walkforward' or 'percent_split')

        Returns:
            Tuple of (task_definition, cluster_name)
        """
        # Special case: Use Compute E (8 CPUs) for walkforward validation with high credits
        if split_type == "walkforward" and required_credits > 25:
            print(f"Using Compute E (8 CPUs) for walkforward validation with {required_credits} credits")
            return 'velolab-compute-E-task-definition:2', 'velolab-compute-cluster-E'

        if required_credits <= 10:
            # Run on the same instance
            return None, None
        elif 10 < required_credits <= 25:
            return 'velolab-compute-A-task-definition:39', 'velolab-compute-cluster-A'
        elif 25 < required_credits <= 40:
            return 'velolab-compute-B-task-definition:2', 'velolab-compute-cluster-B'
        elif 40 < required_credits <= 60:
            return 'velolab-compute-C-task-definition:2', 'velolab-compute-cluster-C'
        else:  # > 60 credits
            return 'velolab-compute-D-task-definition:2', 'velolab-compute-cluster-D'
