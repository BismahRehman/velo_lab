from sqlalchemy.exc import SQLAlchemyError,IntegrityError, DBAPIError
from asyncpg.exceptions import InvalidTextRepresentationError

def get_user_friendly_db_error(error: SQLAlchemyError) -> str:
    """Convert database errors to user-friendly messages"""

    if isinstance(error, IntegrityError):  # Ensure it's an IntegrityError
        error_message = str(error.orig)  # Convert error.orig to string

        # Check for UniqueViolationError using string matching
        if "UniqueViolationError" in error_message and "violates unique constraint" in error_message:
            constraint = error_message.split('violates unique constraint')[1].split('\n')[0].strip('"')
            if 'recipes_name_key' in constraint:
                return "A recipe with this name already exists. Please choose a different name."
            return "This record already exists in the database."

        # Check for ForeignKeyViolationError
        if "ForeignKeyViolationError" in error_message:
            return "Referenced record does not exist."

        # Check for NotNullViolationError
        if "NotNullViolationError" in error_message and "column" in error_message:
            column = error_message.split('column')[1].split('violates')[0].strip()
            return f"Required field '{column}' cannot be empty."
        
        
    # Check for InvalidTextRepresentationError inside DBAPIError
    if isinstance(error, DBAPIError):
        if isinstance(error.orig, InvalidTextRepresentationError) or 'InvalidTextRepresentationError' in str(error.orig):
            return "Please adjust the parameters carefully, it is causing invalid results."


    # Log unexpected errors for debugging
    print(f"Unhandled Database Error: {error}")

    return "Unable to save the recipe. Please try again or contact support if the issue persists."
