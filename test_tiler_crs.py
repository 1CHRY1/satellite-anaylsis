import os
import pyproj

# Fix PROJ_LIB before other imports that might use it
try:
    proj_dir = pyproj.datadir.get_data_dir()
    os.environ['PROJ_LIB'] = proj_dir
    print(f"Setting PROJ_LIB to: {proj_dir}")
except Exception as e:
    print(f"Could not set PROJ_LIB via pyproj: {e}")

import rasterio
import numpy as np
from rasterio.transform import from_origin
from rio_tiler.io import COGReader

def test_32650_tiling():
    # 1. Create a small dummy TIF in EPSG:32650
    path = "test_32650.tif"
    data = np.random.rand(1, 100, 100).astype(np.float32)
    # Bounds in UTM 50N (approx sample area)
    transform = from_origin(500000, 4000000, 30, 30)
    
    try:
        with rasterio.open(
            path,
            'w',
            driver='GTiff',
            height=100,
            width=100,
            count=1,
            dtype='float32',
            crs='EPSG:32650',
            transform=transform,
        ) as dst:
            dst.write(data)
        
        print(f"Created {path}")
        
        # 2. Try to read it with COGReader (simulating titiler)
        with COGReader(path) as cog:
            print("COGReader opened successfully")
            stats = cog.statistics()
            print("Statistics:", stats)
            
            # Try to get a tile (this triggers reprojection to 3857)
            exists = cog.tile_exists(13481, 6214, 14) 
            print(f"Tile exists at z14: {exists}")
            
    except Exception as e:
        print(f"Error: {e}")
    finally:
        if os.path.exists(path):
            os.remove(path)

if __name__ == "__main__":
    test_32650_tiling()
