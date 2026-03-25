import rasterio
from rasterio.mask import mask
from shapely.geometry import box
from rasterio.warp import transform_bounds, calculate_default_transform, reproject, Resampling

def crop_minio_cog(s3_path, bbox_wgs84, out_local_path):
    """
    Reads a COG from MinIO URL, crops it by WGS84 bbox, and saves it locally.
    bbox_wgs84 = [minx, miny, maxx, maxy]
    """
    dst_crs = 'EPSG:32650'
    
    with rasterio.open(s3_path) as src:
        src_crs = src.crs
        
        # Convert WGS84 bbox to image CRS for initial cropping
        if not src_crs.is_geographic:
            bbox_proj = transform_bounds('EPSG:4326', src_crs, *bbox_wgs84)
        else:
            bbox_proj = bbox_wgs84
            
        geom = box(*bbox_proj)
        
        # Initial mask/crop in source CRS to avoid loading entire image
        nodata_val = getattr(src, 'nodata', None)
        if nodata_val is None:
            dtype = str(src.dtypes[0]).lower()
            nodata_val = 0 if 'int' in dtype else -9999.0
            
        cropped_image, cropped_transform = mask(src, [geom], crop=True, nodata=nodata_val)
        
        # Now reproject the cropped data to EPSG:32650
        dst_transform, dst_width, dst_height = calculate_default_transform(
            src_crs, dst_crs, 
            cropped_image.shape[2], cropped_image.shape[1], # Use cropped size (width, height)
            *rasterio.transform.array_bounds(cropped_image.shape[1], cropped_image.shape[2], cropped_transform)
        )
        
        dst_meta = src.meta.copy()
        dst_meta.update({
            "crs": dst_crs,
            "transform": dst_transform,
            "width": dst_width,
            "height": dst_height,
            "nodata": float(nodata_val) if 'float' in str(nodata_val.__class__).lower() else nodata_val,
            "driver": "GTiff"
        })
        
        # Note: we need to adjust cropped_image shape if width/height changed due to reprojection
        with rasterio.open(out_local_path, "w", **dst_meta) as dest:
            reproject(
                source=cropped_image,
                destination=rasterio.band(dest, 1),
                src_transform=cropped_transform,
                src_crs=src_crs,
                dst_transform=dst_transform,
                dst_crs=dst_crs,
                resampling=Resampling.nearest, # Better for classification/masks, fine for LST
                src_nodata=nodata_val,
                dst_nodata=nodata_val
            )
            
        # Get actual bounds in WGS84 for frontend visualization
        bounds_wgs84 = transform_bounds(dst_crs, 'EPSG:4326', *rasterio.transform.array_bounds(dst_height, dst_width, dst_transform))
            
    return out_local_path, bounds_wgs84
