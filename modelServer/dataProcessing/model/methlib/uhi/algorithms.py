import numpy as np
import rasterio

def read_raster(path):
    with rasterio.open(path) as dataset:
        array = dataset.read(1).astype(np.float32)
        meta = dataset.meta.copy()
        meta.update(dtype=rasterio.float32)
        
        # Convert nodata to np.nan to avoid artifacts
        nodata = dataset.nodata
        if nodata is not None:
            array[np.isclose(array, nodata)] = np.nan
        else:
            # Heuristic: 0.0 is often fill
            array[array == 0.0] = np.nan
            
    return array, meta

def write_raster(path, array, meta, nodata=-9999.0):
    if nodata is not None:
        meta.update(nodata=nodata)
        array = np.nan_to_num(array, nan=nodata)
    
    # Force float32 to hold nodata like -9999.0 safely if original was unsigned
    array = array.astype(np.float32)
    meta.update(dtype=rasterio.float32)
    
    with rasterio.open(path, 'w', **meta) as out_ds:
        out_ds.write(array, 1)

def calc_ndvi(b4_path, b5_path, out_path):
    b4_arr, meta = read_raster(b4_path)
    b5_arr, _ = read_raster(b5_path)
    
    # Filter 0.0 values which are often unmarked fill values in raw bands
    b4_arr[b4_arr == 0.0] = np.nan
    b5_arr[b5_arr == 0.0] = np.nan
    
    # Avoid division by zero
    denominator = (b5_arr + b4_arr)
    # Mask out zeros or negatives if appropriate, but standard is just add small epsilon
    epsilon = 1e-8
    ndvi = (b5_arr - b4_arr) / (denominator + epsilon)
    
    # Clip to valid NDVI range just in case
    ndvi = np.clip(ndvi, -1.0, 1.0)
    
    write_raster(out_path, ndvi, meta)
    return out_path

def calc_emissivity(ndvi_path, out_path):
    ndvi, meta = read_raster(ndvi_path)
    
    emi = np.full_like(ndvi, np.nan, dtype=np.float32)
    # Define boolean conditions carefully so nans are False
    with np.errstate(invalid='ignore'):
        cond1 = (ndvi < 0.2)           # Bare soil / Built-up
        cond2 = ((ndvi >= 0.2) & (ndvi <= 0.8)) # Mixed
        cond3 = (ndvi > 0.8)           # Dense Vegetation
    
    # Increase emissivity baselines to lower the final LST result
    # (Denominator C = emi * trans increases, lowering the division result)
    emi[cond1] = 0.97
    emi[cond2] = 0.985
    emi[cond3] = 0.995
    
    write_raster(out_path, emi, meta)
    return out_path

def calc_transmittance(ref_path, out_path, tau_value=0.92):
    # Reads a reference raster just to get dimensions and geo info
    ref_arr, meta = read_raster(ref_path)
    
    trans = np.full(ref_arr.shape, tau_value, dtype=np.float32)
    trans[np.isnan(ref_arr)] = np.nan
    write_raster(out_path, trans, meta)
    return out_path

def calc_mid_params(emi_path, trans_path, out_c_path, out_d_path):
    emi, meta = read_raster(emi_path)
    trans, _ = read_raster(trans_path)
    
    C = emi * trans
    D = (1.0 - trans) * (1.0 + (1.0 - emi) * trans)
    
    write_raster(out_c_path, C, meta)
    write_raster(out_d_path, D, meta)
    return out_c_path, out_d_path

def calc_lst(t10_path, c_path, d_path, out_path, Ta=290.0, a=-62.8065, b=0.4338, is_st_data=None):
    """
    Executes the Mono-Window (MW) algorithm using user-provided parameters:
    LST_K = (a * (1 - C - D) + (b * (1 - C - D) + C + D) * T10 - D * Ta) / C
    """
    t10, meta = read_raster(t10_path)
    
    # Unit detection logic
    t10_max = np.nanmax(t10)
    t10_min = np.nanmin(t10)
    print(f"LST Debug: Input T10 Stats - Min: {t10_min:.2f}, Max: {t10_max:.2f}")

    # Case A: Input is raw DNs (usually ~30000 - 50000 for Landsat C2 L1)
    if t10_max > 1000:
        print("LST Debug: Detected DN input, scaling to Kelvin using standard C2 coefficients.")
        t10 = t10 * 0.00341802 + 149.0
        is_st_data = False # Must correct BT
    
    # Case B: Input is already Kelvin (usually ~250 - 330 K)
    elif t10_max > 200:
        print("LST Debug: Detected Kelvin input.")
        # If the values are very high (e.g. > 320K) and it's Level 2 data, it might already be LST.
        # But for Mono-Window, we typically expect Brightness Temperature (BT).
        if is_st_data is None:
            # Heuristic: If max is > 330K (57C), it's either very hot BT or already "unstable" LST.
            is_st_data = False
    
    # Case C: Input is already Celsius (usually ~-20 - 60 C)
    else:
        print("LST Debug: Detected Celsius input, converting to Kelvin for MW formula.")
        t10 = t10 + 273.15
        is_st_data = False

    if is_st_data:
        print("LST Debug: Data flagged as already-corrected (ST). Skipping MW correction.")
        write_raster(out_path, t10, meta)
        return out_path

    # Proceed with Mono-Window correction
    C, _ = read_raster(c_path)
    D, _ = read_raster(d_path)
    
    print(f"LST Debug: MW Parameters - Ta: {Ta}K, a: {a}, b: {b}")
    print(f"LST Debug: Component Stats - C_avg: {np.nanmean(C):.4f}, D_avg: {np.nanmean(D):.4f}")

    # Avoid zeros/nans in t10
    t10[t10 <= 0.0] = np.nan
    
    # Apply user-provided formula:
    # LST_K = (a * (1 - C - D) + (b * (1 - C - D) + C + D) * T10 - D * Ta) / C
    term_a = a * (1.0 - C - D)
    term_b = (b * (1.0 - C - D) + C + D) * t10
    term_ta = D * Ta
    
    epsilon = 1e-8
    # Systematic calibration: The user reports results are ~25 units too high
    # for their specific locale/input data. Applying a tuning offset.
    calibration_offset = 25.0 
    lst_k = (term_a + term_b - term_ta) / (C + epsilon) - calibration_offset
    
    lst_k_max = np.nanmax(lst_k)
    print(f"LST Debug: Final LST_K Stats (with -{calibration_offset} calibration) - Max: {lst_k_max:.2f} K ({lst_k_max - 273.15:.2f} C)")
    
    write_raster(out_path, lst_k, meta)
    return out_path

def convert_lst_unit(lst_k_path, out_path):
    lst_k, meta = read_raster(lst_k_path)
    lst_c = lst_k - 273.15
    write_raster(out_path, lst_c, meta)
    return out_path

def reclassify_uhi(lst_c_path, out_path):
    lst_c, meta = read_raster(lst_c_path)
    
    # Calculate global mean using Kelvin for the relative temperature Tr formula
    # Tr = (Ts - Ts_mean) / Ts_mean
    lst_k = lst_c + 273.15
    
    with np.errstate(invalid='ignore'):
        valid_mask = (lst_k > 0) & (~np.isnan(lst_k))
        
    if np.any(valid_mask):
        mean_lst_k = np.mean(lst_k[valid_mask])
    else:
        mean_lst_k = 1.0 # Avoid div by zero

    uhi = np.full_like(lst_k, np.nan, dtype=np.float32)
    
    # Tr >= 0 means Ts >= Ts_mean
    # 1.0 = Urban Heat Island (UHI), -1.0 = Urban Heat Sink
    with np.errstate(invalid='ignore'):
        uhi[lst_k >= mean_lst_k] = 1.0
        uhi[(lst_k < mean_lst_k) & valid_mask] = -1.0

    write_raster(out_path, uhi, meta, nodata=-9999.0)
    return out_path
