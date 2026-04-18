# Recipe History System

## Overview

The Recipe History System provides comprehensive tracking and reversion capabilities for recipes in the Velo application. This system addresses the client's requirement to "add a history log that tracks each new run and provide the user the ability to revert back to a previous run."

## Architecture

### Database Design

The system uses a sophisticated database design that separates large data fields from regular snapshot data to optimize storage and performance:

#### Core Tables

1. **`recipe_history`** - Main tracking table
   - `id`: Unique identifier
   - `recipe_id`: Reference to the recipe
   - `version_number`: Sequential version number
   - `created_at`: Timestamp
   - `created_by`: User who made the change
   - `change_type`: Type of change ('create', 'update', 'backtest')
   - `change_description`: Human-readable description

2. **`recipe_snapshots`** - Recipe data (excluding large fields)
   - Basic recipe information (name, description, status, etc.)
   - Excludes `is_wf_pred_bt` and `os_wf_pred_bt` (stored separately)

3. **`time_config_snapshots`** - Time configuration data
   - Start/end dates, prediction horizon, train/test days

4. **`feature_config_snapshots`** - Feature configuration data
   - Selected features for the recipe

5. **`model_config_snapshots`** - Model configuration data
   - Model parameters, PCA settings, etc.

6. **`backtest_snapshots`** - Backtest result data (excluding large fields)
   - Metrics, trading parameters, etc.
   - Excludes `equity_curve` (stored separately)

#### Large Data Storage

7. **`recipe_large_data`** - Separate storage for large recipe fields
   - `is_wf_pred_bt`: Walk-forward prediction data
   - `os_wf_pred_bt`: Out-of-sample prediction data

8. **`backtest_large_data`** - Separate storage for large backtest fields
   - `equity_curve`: Large equity curve data

### Service Layer

The `RecipeHistoryService` class provides:

- **`create_recipe_snapshot()`**: Creates complete snapshots of recipes
- **`get_recipe_history()`**: Retrieves full history with all data
- **`revert_recipe_to_version()`**: Reverts recipes to specific versions
- **`get_recipe_version_details()`**: Gets detailed version information

### API Endpoints

#### History Management

- `GET /api/v2/recipes/{recipe_id}/history` - Get complete recipe history
- `GET /api/v2/recipes/{recipe_id}/history/{version_number}` - Get specific version details
- `GET /api/v2/recipes/{recipe_id}/history/summary` - Get history summary (lightweight)
- `POST /api/v2/recipes/{recipe_id}/revert/{version_number}` - Revert to specific version

#### Automatic History Tracking

History snapshots are automatically created when:
- New recipes are created
- Recipes are updated
- Backtests are run

## Key Features

### 1. Efficient Large Data Handling

The system addresses the challenge of large data fields (`is_wf_pred_bt`, `os_wf_pred_bt`, `equity_curve`) by:

- Storing large data in separate tables
- Using foreign key relationships to link data
- Avoiding duplication of large data in regular snapshots
- Optimizing query performance with proper indexing

### 2. Complete State Restoration

When reverting a recipe, the system:

- Restores all recipe data
- Restores time configuration
- Restores feature configurations
- Restores model configurations (handles multiple models per recipe)
- Restores backtest results
- Restores large data fields
- Creates a new history entry for the reversion

### 3. Version Management

- Sequential version numbering per recipe
- Timestamp tracking for all changes
- Change type classification
- Human-readable change descriptions

### 4. Performance Optimization

- Separate storage for large data prevents bloating of main tables
- Proper indexing for fast queries
- Lazy loading of large data when not needed
- Summary endpoints for lightweight history browsing

## Usage Examples

### Creating a Recipe (Automatic History)

```python
# When a recipe is created, history is automatically tracked
POST /api/v2/recipes
# Creates initial history snapshot with change_type="create"
```

### Updating a Recipe (Automatic History)

```python
# When a recipe is updated, history is automatically tracked
PATCH /api/v2/recipes/{recipe_id}
# Creates history snapshot with change_type="update"
```

### Running a Backtest (Automatic History)

```python
# When a backtest is run, history is automatically tracked
POST /api/v2/recipes/{recipe_id}/backtest
# Creates history snapshot with change_type="backtest"
```

### Viewing Recipe History

```python
# Get complete history
GET /api/v2/recipes/{recipe_id}/history

# Get specific version details
GET /api/v2/recipes/{recipe_id}/history/3

# Get lightweight summary
GET /api/v2/recipes/{recipe_id}/history/summary
```

### Reverting a Recipe

```python
# Revert to version 2
POST /api/v2/recipes/{recipe_id}/revert/2
# This will:
# 1. Restore recipe to version 2 state
# 2. Create new history entry for the reversion
# 3. Return success confirmation
```

## Database Migration

Run the migration to create the history tables:

```bash
alembic upgrade head
```

The migration file is located at: `alembic/versions/recipe_history_tables.py`

## Error Handling

The system includes comprehensive error handling:

- History creation failures don't break main operations
- Detailed logging for debugging
- User-friendly error messages
- Rollback capabilities for failed operations

## Security

- User authentication required for all operations
- Users can only access their own recipe history
- Admin users have additional privileges
- Input validation for all parameters

## Performance Considerations

1. **Large Data Storage**: Large fields are stored separately to prevent table bloat
2. **Indexing**: Proper indexes on frequently queried fields
3. **Lazy Loading**: Large data is only loaded when specifically requested
4. **Summary Endpoints**: Lightweight endpoints for browsing history
5. **Efficient Queries**: Optimized database queries with proper joins

## Future Enhancements

Potential improvements for the system:

1. **Data Compression**: Compress large JSON fields
2. **Archival**: Move old history to separate storage
3. **Diff Generation**: Show differences between versions
4. **Bulk Operations**: Batch history operations
5. **Analytics**: Track usage patterns and performance metrics

## Troubleshooting

### Common Issues

1. **History Creation Fails**: Check database permissions and table existence
2. **Large Data Not Loading**: Verify foreign key relationships
3. **Reversion Fails**: Check that target version exists
4. **Performance Issues**: Review indexing and query optimization

### Logging

The system provides detailed logging for:
- History creation events
- Reversion operations
- Error conditions
- Performance metrics

Check application logs for detailed information about history operations.

## Conclusion

The Recipe History System provides a robust, scalable solution for tracking recipe changes and enabling reversion capabilities. The architecture efficiently handles large data while maintaining performance and providing comprehensive functionality for recipe management.
