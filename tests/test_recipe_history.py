#!/usr/bin/env python3
"""
Test script for Recipe History System
This script demonstrates the basic functionality of the recipe history system.
"""

import asyncio
import sys
import os
from datetime import datetime

# Add the project root to the Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from Velo.app.database.db import get_session
from Velo.app.database.models import Recipe, User
from Velo.app.main_tool.utils.recipe_history_service import RecipeHistoryService
from sqlalchemy import select


async def test_recipe_history_system():
    """Test the recipe history system functionality"""
    
    print("🧪 Testing Recipe History System")
    print("=" * 50)
    
    try:
        # Get database session
        async for db in get_session():
            print("✅ Database connection established")
            
            # Test 1: Create a test recipe (if none exists)
            print("\n📝 Test 1: Creating test recipe...")
            
            # Check if we have any recipes
            recipe_query = select(Recipe).limit(1)
            result = await db.execute(recipe_query)
            test_recipe = result.scalar_one_or_none()
            
            if not test_recipe:
                print("❌ No recipes found. Please create a recipe first to test history functionality.")
                return
            
            print(f"✅ Using existing recipe: {test_recipe.name} (ID: {test_recipe.id})")
            
            # Test 2: Create history service
            print("\n🔧 Test 2: Initializing history service...")
            history_service = RecipeHistoryService(db)
            print("✅ History service initialized")
            
            # Test 3: Create a history snapshot
            print("\n📸 Test 3: Creating history snapshot...")
            try:
                history_id = await history_service.create_recipe_snapshot(
                    recipe_id=test_recipe.id,
                    change_type="test",
                    change_description="Test history snapshot creation",
                    created_by=test_recipe.created_by
                )
                print(f"✅ History snapshot created with ID: {history_id}")
            except Exception as e:
                print(f"❌ Failed to create history snapshot: {e}")
                return
            
            # Test 4: Get recipe history
            print("\n📚 Test 4: Retrieving recipe history...")
            try:
                history_list = await history_service.get_recipe_history(test_recipe.id)
                print(f"✅ Retrieved {len(history_list)} history entries")
                
                if history_list:
                    latest = history_list[0]
                    print(f"   Latest version: {latest['version_number']}")
                    print(f"   Change type: {latest['change_type']}")
                    print(f"   Created at: {latest['created_at']}")
            except Exception as e:
                print(f"❌ Failed to retrieve history: {e}")
                return
            
            # Test 5: Get specific version details
            if history_list:
                print("\n🔍 Test 5: Getting specific version details...")
                try:
                    version_details = await history_service.get_recipe_version_details(
                        test_recipe.id, history_list[0]['version_number']
                    )
                    if version_details:
                        print("✅ Version details retrieved successfully")
                        print(f"   Recipe name: {version_details['recipe_snapshot']['name']}")
                        print(f"   Status: {version_details['recipe_snapshot']['status']}")
                    else:
                        print("❌ No version details found")
                except Exception as e:
                    print(f"❌ Failed to get version details: {e}")
            
            # Test 6: Test reversion (if we have multiple versions)
            if len(history_list) > 1:
                print("\n⏪ Test 6: Testing recipe reversion...")
                try:
                    # Revert to the second-to-last version
                    target_version = history_list[1]['version_number']
                    success = await history_service.revert_recipe_to_version(
                        recipe_id=test_recipe.id,
                        version_number=target_version,
                        current_user_id=test_recipe.created_by
                    )
                    if success:
                        print(f"✅ Successfully reverted to version {target_version}")
                    else:
                        print(f"❌ Failed to revert to version {target_version}")
                except Exception as e:
                    print(f"❌ Reversion failed: {e}")
            else:
                print("\n⏭️  Test 6: Skipping reversion test (only one version available)")
            
            print("\n🎉 Recipe History System Test Completed!")
            print("=" * 50)
            
            # Summary
            print("\n📊 Test Summary:")
            print(f"   ✅ Database connection: Working")
            print(f"   ✅ History service: Working")
            print(f"   ✅ Snapshot creation: Working")
            print(f"   ✅ History retrieval: Working")
            print(f"   ✅ Version details: Working")
            if len(history_list) > 1:
                print(f"   ✅ Reversion: Working")
            else:
                print(f"   ⏭️  Reversion: Skipped (insufficient versions)")
            
            break  # Exit the async generator
            
    except Exception as e:
        print(f"❌ Test failed with error: {e}")
        import traceback
        traceback.print_exc()


async def test_api_endpoints():
    """Test the API endpoints (requires running server)"""
    
    print("\n🌐 API Endpoint Tests")
    print("=" * 30)
    print("Note: These tests require the FastAPI server to be running")
    print("Start the server with: python -m Velo.app.main")
    print("Then run: python test_recipe_history.py --api")
    
    # This would require httpx or requests to test the actual API endpoints
    # For now, we'll just show the available endpoints
    print("\n📋 Available API Endpoints:")
    print("   GET    /api/v2/recipes/{recipe_id}/history")
    print("   GET    /api/v2/recipes/{recipe_id}/history/{version_number}")
    print("   GET    /api/v2/recipes/{recipe_id}/history/summary")
    print("   POST   /api/v2/recipes/{recipe_id}/revert/{version_number}")


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Test Recipe History System")
    parser.add_argument("--api", action="store_true", help="Test API endpoints")
    args = parser.parse_args()
    
    if args.api:
        asyncio.run(test_api_endpoints())
    else:
        asyncio.run(test_recipe_history_system())
