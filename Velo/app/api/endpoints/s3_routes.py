
@router.get("/api/v1/recipes/{recipe_id}/data/{date}")
async def get_recipe_data(recipe_id: str, date: str, data_types: str = None):
    """Get recipe data from S3 using the new separated structure"""
    try:
        # Parse data types if provided
        requested_types = None
        if data_types:
            requested_types = [t.strip() for t in data_types.split(',')]
        
        data = s3_service.download_backtest_data_separated(recipe_id, date, requested_types)
        return data
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.get("/api/v1/recipes/{recipe_id}/dates")
async def get_recipe_dates(recipe_id: str):
    """Get all available dates for a recipe using the new structure"""
    try:
        dates = s3_service.list_recipe_dates_improved(recipe_id)
        return {"dates": dates}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.get("/api/v1/recipes/{recipe_id}/timestamps")
async def get_recipe_timestamps(recipe_id: str):
    """Get all available timestamps for a recipe using the timezone-aware structure"""
    try:
        timestamps = s3_service.list_recipe_timestamps(recipe_id)
        return {"timestamps": timestamps}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.get("/api/v1/recipes/{recipe_id}/data/timestamp/{timestamp_folder}")
async def get_recipe_data_by_timestamp(recipe_id: str, timestamp_folder: str, data_types: str = None):
    """Get recipe data by timestamp folder using the timezone-aware structure"""
    try:
        # Parse data types if provided
        requested_types = None
        if data_types:
            requested_types = [t.strip() for t in data_types.split(',')]
        
        data = s3_service.download_backtest_data_by_timestamp(recipe_id, timestamp_folder, requested_types)
        return data
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/api/v1/backtest/{backtest_id}/data")
async def get_backtest_data(backtest_id: str, data_types: str = None):
    """Get backtest data from S3 or database using the new separated structure"""
    async with get_session() as session:
        backtest = await session.get(BacktestResult, backtest_id)
        if not backtest:
            raise HTTPException(status_code=404, detail="Backtest not found")
        
        if backtest.s3_url_BT:
            # Data is in S3 using new structure
            try:
                # Parse data types if provided
                requested_types = None
                if data_types:
                    requested_types = [t.strip() for t in data_types.split(',')]
                
                data = s3_service.download_backtest_data_separated(
                    backtest.recipe_id, 
                    backtest.s3_date, 
                    requested_types
                )
                return data
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"S3 error: {str(e)}")
        else:
            # Data is in database - check if columns contain S3 URLs or JSON data
            result = {}
            
            # Helper function to get data from S3 URL or return JSON directly
            async def get_data_from_field(field_value, data_type_name):
                if not field_value:
                    return None
                
                # Check if it's an S3 URL (starts with https://)
                if isinstance(field_value, str) and field_value.startswith('https://'):
                    try:
                        # Extract the S3 key from the URL
                        s3_key = field_value.split('.com/')[-1] if '.com/' in field_value else field_value
                        # Download from S3
                        response = s3_service.s3_client.get_object(
                            Bucket=s3_service.bucket_name, 
                            Key=s3_key
                        )
                        return json.loads(response['Body'].read())
                    except Exception as e:
                        # If S3 download fails, return the URL as is
                        return field_value
                else:
                    # It's JSON data, return as is
                    return field_value
            
            if not data_types or 'metrics' in data_types:
                result['metrics'] = await get_data_from_field(backtest.metrics, 'metrics')
            if not data_types or 'activity' in data_types:
                result['activity'] = await get_data_from_field(backtest.activity, 'activity')
            if not data_types or 'equity_curve' in data_types:
                result['equity_curve'] = await get_data_from_field(backtest.equity_curve, 'equity_curve')
            if not data_types or 'summary' in data_types:
                result['summary'] = await get_data_from_field(backtest.summary, 'summary')
            if not data_types or 'feature_importance' in data_types:
                result['feature_importance'] = await get_data_from_field(backtest.feature_importance, 'feature_importance')
            if not data_types or 'trading_parameters' in data_types:
                result['trading_parameters'] = await get_data_from_field(backtest.trading_parameters, 'trading_parameters')
            if not data_types or 'predictions' in data_types:
                result['predictions'] = await get_data_from_field(backtest.latest_predictions, 'predictions')
            if not data_types or 'probabilities' in data_types:
                result['probabilities'] = await get_data_from_field(backtest.latest_probabilities, 'probabilities')
            if not data_types or 'is_wf_pred_bt' in data_types:
                if backtest.recipe:
                    result['is_wf_pred_bt'] = await get_data_from_field(backtest.recipe.is_wf_pred_bt, 'is_wf_pred_bt')
                else:
                    result['is_wf_pred_bt'] = None
            if not data_types or 'os_wf_pred_bt' in data_types:
                if backtest.recipe:
                    result['os_wf_pred_bt'] = await get_data_from_field(backtest.recipe.os_wf_pred_bt, 'os_wf_pred_bt')
                else:
                    result['os_wf_pred_bt'] = None
            
            return result


@router.delete("/api/v1/recipes/{recipe_id}/data/{date}")
async def delete_recipe_date_data(recipe_id: str, date: str):
    """Delete all data for a specific recipe date"""
    try:
        success = s3_service.delete_recipe_date_data(recipe_id, date)
        if success:
            return {"message": f"Successfully deleted all data for recipe {recipe_id} on {date}"}
        else:
            raise HTTPException(status_code=500, detail="Failed to delete data")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/api/v1/recipes/{recipe_id}/data")
async def delete_recipe_all_data(recipe_id: str):
    """Delete all data for a recipe (all timestamped folders)"""
    try:
        success = s3_service.delete_recipe_all_data(recipe_id)
        if success:
            return {"message": f"Successfully deleted all S3 data for recipe {recipe_id}"}
        else:
            raise HTTPException(status_code=500, detail="Failed to delete S3 data")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))