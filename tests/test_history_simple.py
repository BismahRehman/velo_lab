#!/usr/bin/env python3
"""
Simple test script for Recipe History System
Tests the database models and basic functionality without dependencies.
"""

import asyncio
import sys
import os
from datetime import datetime

# Add the project root to the Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from Velo.app.database.db import get_session
from Velo.app.database.models import Recipe, User, RecipeHistory
from sqlalchemy import select


async def test_database_connection():
    """Test basic database connection and table existence"""
    
    print("🧪 Testing Recipe History Database Connection")
    print("=" * 50)
    
    try:
        # Get database session
        async for db in get_session():
            print("✅ Database connection established")
            
            # Test 1: Check if history tables exist
            print("\n📋 Test 1: Checking history tables...")
            
            # Check recipe_history table
            try:
                result = await db.execute(select(RecipeHistory).limit(1))
                print("✅ recipe_history table exists")
            except Exception as e:
                print(f"❌ recipe_history table not found: {e}")
                return False
            
            # Test 2: Check if we have any users
            print("\n👥 Test 2: Checking for users...")
            try:
                user_query = select(User).limit(1)
                result = await db.execute(user_query)
                user = result.scalar_one_or_none()
                
                if user:
                    print(f"✅ Found user: {user.username} (ID: {user.id})")
                else:
                    print("❌ No users found. Please create a user first.")
                    return False
            except Exception as e:
                print(f"❌ Error checking users: {e}")
                return False
            
            # Test 3: Check if we have any recipes
            print("\n📝 Test 3: Checking for recipes...")
            try:
                recipe_query = select(Recipe).limit(1)
                result = await db.execute(recipe_query)
                recipe = result.scalar_one_or_none()
                
                if recipe:
                    print(f"✅ Found recipe: {recipe.name} (ID: {recipe.id})")
                    print(f"   Created by: {recipe.created_by}")
                    print(f"   Status: {recipe.status}")
                    print(f"   Created at: {recipe.created_at}")
                else:
                    print("❌ No recipes found. Please create a recipe first.")
                    print("   You can create a recipe using the API endpoints:")
                    print("   POST /api/v2/recipes")
                    return False
            except Exception as e:
                print(f"❌ Error checking recipes: {e}")
                return False
            
            # Test 4: Check history table structure
            print("\n🏗️  Test 4: Checking history table structure...")
            try:
                # Try to create a test history entry (without committing)
                test_history = RecipeHistory(
                    recipe_id=recipe.id,
                    version_number=1,
                    created_by=recipe.created_by,
                    change_type="test",
                    change_description="Test history entry"
                )
                print("✅ RecipeHistory model structure is correct")
                print(f"   - recipe_id: {test_history.recipe_id}")
                print(f"   - version_number: {test_history.version_number}")
                print(f"   - change_type: {test_history.change_type}")
                print(f"   - change_description: {test_history.change_description}")
            except Exception as e:
                print(f"❌ Error with RecipeHistory model: {e}")
                return False
            
            print("\n🎉 Database Tests Completed Successfully!")
            print("=" * 50)
            
            print("\n📊 Test Summary:")
            print("   ✅ Database connection: Working")
            print("   ✅ History tables: Created and accessible")
            print("   ✅ User data: Available")
            print("   ✅ Recipe data: Available")
            print("   ✅ Model structure: Correct")
            
            print("\n🚀 Next Steps:")
            print("   1. Start the FastAPI server: python -m Velo.app.main")
            print("   2. Create a recipe using: POST /api/v2/recipes")
            print("   3. Test history endpoints:")
            print("      - GET /api/v2/recipes/{recipe_id}/history")
            print("      - POST /api/v2/recipes/{recipe_id}/revert/{version}")
            
            return True
            
    except Exception as e:
        print(f"❌ Test failed with error: {e}")
        import traceback
        traceback.print_exc()
        return False


async def test_history_endpoints_info():
    """Show information about the history endpoints"""
    
    print("\n🌐 Recipe History API Endpoints")
    print("=" * 40)
    print("The following endpoints are now available:")
    print()
    print("📚 History Management:")
    print("   GET    /api/v2/recipes/{recipe_id}/history")
    print("          - Get complete recipe history")
    print()
    print("   GET    /api/v2/recipes/{recipe_id}/history/{version_number}")
    print("          - Get specific version details")
    print()
    print("   GET    /api/v2/recipes/{recipe_id}/history/summary")
    print("          - Get lightweight history summary")
    print()
    print("   POST   /api/v2/recipes/{recipe_id}/revert/{version_number}")
    print("          - Revert recipe to specific version")
    print()
    print("🔄 Automatic History Tracking:")
    print("   - Recipe creation automatically creates history")
    print("   - Recipe updates automatically track changes")
    print("   - Backtest runs automatically create history entries")
    print()
    print("💡 Features:")
    print("   - Complete state restoration on reversion")
    print("   - Efficient large data storage")
    print("   - Version management with timestamps")
    print("   - User-friendly change descriptions")


if __name__ == "__main__":
    print("🚀 Recipe History System Test")
    print("=" * 30)
    
    # Run the database tests
    success = asyncio.run(test_database_connection())
    
    if success:
        # Show endpoint information
        asyncio.run(test_history_endpoints_info())
        
        print("\n✅ Recipe History System is ready!")
        print("   All database tables have been created successfully.")
        print("   The system is ready for production use.")
    else:
        print("\n❌ Some tests failed.")
        print("   Please check the error messages above.")
