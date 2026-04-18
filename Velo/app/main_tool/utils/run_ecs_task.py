import boto3
from typing import Optional, Dict, Tuple, Any
import json
from .ecs_utils import ECSTaskManager

def run_ecs_task(
    cluster: str,
    task_definition: str,
    region_name: Optional[str] = None,
    subnets: Optional[list] = None,
    security_groups: Optional[list] = None,
    container_name: Optional[str] = None,
    environment_variables: Optional[Dict[str, str]] = None,
    assign_public_ip: bool = True,
    recipe_id: Optional[str] = None
) -> Dict[str, Any]:
    ecs_client = boto3.client('ecs', region_name=region_name)
    
    # Prepare run_task parameters
    run_task_params = {
        'cluster': cluster,
        'taskDefinition': task_definition,
        'launchType': 'FARGATE',
    }
    
    # If task requires awsvpc network mode, set up network configuration
    network_config = {
            "awsvpcConfiguration": {
                "subnets": subnets,
                "securityGroups": security_groups,
                "assignPublicIp": "ENABLED" if assign_public_ip else "DISABLED",
            }
        }
        
    network_config['awsvpcConfiguration']['securityGroups'] = security_groups
        
    run_task_params['networkConfiguration'] = network_config
    
    # Add container overrides for environment variables
    if environment_variables:
        if not container_name:
            raise ValueError("container_name is required when passing environment_variables")
        
        env_list = [{'name': key, 'value': value} for key, value in environment_variables.items()]
        
        run_task_params['overrides'] = {
            'containerOverrides': [
                {
                    'name': container_name,
                    'environment': env_list
                }
            ]
        }
    
    # Run the task
    try:
        response = ecs_client.run_task(**run_task_params)
        
        # If task was started successfully and we have a recipe_id, track it
        if response.get('tasks') and recipe_id:
            task_arn = response['tasks'][0].get('taskArn')
            if task_arn:
                ECSTaskManager.track_ecs_task(
                    recipe_id=recipe_id,
                    cluster=cluster,
                    task_arn=task_arn
                )
                
        return response
        
    except Exception as e:
        error_msg = str(e)
        # Clean up tracking if task failed to start
        if recipe_id:
            ECSTaskManager.cleanup_ecs_task(recipe_id)
        raise Exception(f"Error running ECS task: {error_msg}")

