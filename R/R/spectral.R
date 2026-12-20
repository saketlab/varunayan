.safe_spectral_ratio <- function(num, denom) {
  out <- num / denom
  if (inherits(out, "SpatRaster")) {
    terra::ifel(denom == 0, NA_real_, out)
  } else {
    out[!is.na(denom) & denom == 0] <- NaN
    out
  }
}

#' Normalized Difference Vegetation Index
#'
#' `NDVI = (NIR - Red) / (NIR + Red)` from surface reflectance, e.g. Landsat 8-9
#' bands 5 and 4, Sentinel-2 bands 8 and 4, or MODIS bands 2 and 1. Works on
#' numeric vectors and on `terra::SpatRaster` layers.
#'
#' @param nir Near-infrared reflectance.
#' @param red Red reflectance.
#' @return NDVI in the range -1 to 1, the same shape as the inputs. Zero
#'   denominators return `NaN` (`NA` for `SpatRaster`).
#' @references Tucker, C.J. (1979). Red and photographic infrared linear
#'   combinations for monitoring vegetation. Remote Sensing of Environment,
#'   8(2), 127-150. \doi{10.1016/0034-4257(79)90013-0}
#' @seealso [ndbi()], [evi()]
#' @export
#' @examples
#' ndvi(nir = 0.45, red = 0.08)
ndvi <- function(nir, red) {
  .safe_spectral_ratio(nir - red, nir + red)
}

#' Normalized Difference Built-up Index
#'
#' `NDBI = (SWIR - NIR) / (SWIR + NIR)` from surface reflectance, using the
#' 1.55-1.75 um shortwave infrared band, e.g. Landsat 8-9 bands 6 and 5,
#' Sentinel-2 bands 11 and 8, or Landsat 5 TM bands 5 and 4 as in Zha et al.
#' (2003). Positive values indicate built-up or bare surfaces. Works on numeric
#' vectors and on `terra::SpatRaster` layers.
#'
#' @param swir Shortwave infrared reflectance.
#' @param nir Near-infrared reflectance.
#' @return NDBI in the range -1 to 1, the same shape as the inputs. Zero
#'   denominators return `NaN` (`NA` for `SpatRaster`).
#' @references Zha, Y., Gao, J. & Ni, S. (2003). Use of normalized difference
#'   built-up index in automatically mapping urban areas from TM imagery.
#'   International Journal of Remote Sensing, 24(3), 583-594.
#'   \doi{10.1080/01431160304987}
#' @seealso [ndvi()], [evi()]
#' @export
#' @examples
#' ndbi(swir = 0.30, nir = 0.22)
ndbi <- function(swir, nir) {
  .safe_spectral_ratio(swir - nir, swir + nir)
}

#' Enhanced Vegetation Index
#'
#' `EVI = G * (NIR - Red) / (NIR + C1 * Red - C2 * Blue + L)` from surface
#' reflectance (Huete et al., 2002), using MODIS bands 2 (NIR), 1 (Red) and
#' 3 (Blue), or equivalent Landsat / Sentinel-2 bands. Reduces canopy background
#' and atmospheric aerosol effects compared with NDVI. Works on numeric vectors
#' and on `terra::SpatRaster` layers.
#'
#' @param nir Near-infrared reflectance.
#' @param red Red reflectance.
#' @param blue Blue reflectance.
#' @param g Gain factor (default `2.5`).
#' @param c1 Aerosol resistance coefficient for the red band (default `6.0`).
#' @param c2 Aerosol resistance coefficient for the blue band (default `7.5`).
#' @param l Canopy background adjustment factor (default `1.0`).
#' @return EVI values, the same shape as the inputs. Zero denominators return
#'   `NaN` (`NA` for `SpatRaster`).
#' @references Huete, A., Didan, K., Miura, T., Rodriguez, E.P., Gao, X. &
#'   Ferreira, L.G. (2002). Overview of the radiometric and biophysical
#'   performance of the MODIS vegetation indices. Remote Sensing of
#'   Environment, 83(1-2), 195-213. \doi{10.1016/S0034-4257(02)00096-2}
#' @seealso [ndvi()], [ndbi()]
#' @export
#' @examples
#' evi(nir = 0.45, red = 0.08, blue = 0.04)
evi <- function(nir, red, blue, g = 2.5, c1 = 6.0, c2 = 7.5, l = 1.0) {
  .safe_spectral_ratio(g * (nir - red), nir + c1 * red - c2 * blue + l)
}
