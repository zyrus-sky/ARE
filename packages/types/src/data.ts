/**
 * Typed data artifacts — implementation_plan.md §2 "Data type".
 *
 * Every artifact is a file addressed by content hash plus a metadata sidecar.
 * The metadata is what makes conversions deterministic (spacing, CRS, band
 * order, units) instead of guessed; see implementation_plan.md §4 gap G3.
 * Python mirror: services/common/are_types/data.py
 */

export type DataTypeName =
  | 'Table'
  | 'Raster'
  | 'Volume'
  | 'Image2D'
  | 'LabelMap'
  | 'Detections'
  | 'Geometry'
  | 'TimeSeries'
  | 'Sequence'
  | 'Structure'
  | 'Audio'
  | 'Document'
  | 'EntityRef';

export interface TableMeta {
  columns: { name: string; dtype: string; unit?: string }[];
  rows?: number;
}

export interface BandMeta {
  name: string;
  wavelength_nm?: number;
  /** physical = raw * scale + offset (e.g. Sentinel-2 L2A reflectance scale 0.0001) */
  scale?: number;
  offset?: number;
  unit?: string;
}

export interface RasterMeta {
  /** e.g. "EPSG:32643" */
  crs: string;
  /** GDAL-style affine geotransform */
  transform: [number, number, number, number, number, number];
  width: number;
  height: number;
  bands: BandMeta[];
  nodata?: number | null;
  /** ISO 8601 acquisition time */
  datetime?: string;
  sensor?: string;
}

export type ImagingModality = 'CT' | 'MR' | 'PET' | 'US' | 'XR' | 'other';

export interface VolumeMeta {
  modality: ImagingModality;
  shape: [number, number, number];
  spacing_mm: [number, number, number];
  /** Axis orientation code, e.g. "RAS" or "LPS" */
  orientation: string;
  /** e.g. "HU" for CT */
  units?: string;
}

export interface Image2DMeta {
  width: number;
  height: number;
  channels: number;
  color_space?: 'RGB' | 'RGBA' | 'gray' | 'multispectral';
  pixel_size_um?: number;
}

export interface LabelMapMeta {
  /** DataRef.id of the Raster / Volume / Image2D the mask is aligned to */
  aligned_to: string;
  labels: Record<string, string>;
}

export interface DetectionsMeta {
  coordinate_space: 'pixel' | 'voxel' | 'geo';
  crs?: string;
  classes: string[];
  count?: number;
}

export interface GeometryMeta {
  /** GeoJSON coordinates are EPSG:4326 unless stated */
  crs: string;
  feature_count?: number;
}

export interface TimeSeriesMeta {
  time_column: string;
  value_columns: string[];
  sampling?: string;
  unit?: string;
}

export interface SequenceMeta {
  alphabet: 'protein' | 'dna' | 'rna';
  count: number;
}

export interface StructureMeta {
  format: 'pdb' | 'mmcif';
  chains: string[];
}

export interface AudioMeta {
  sample_rate: number;
  channels: number;
  duration_s: number;
}

export interface DocumentMeta {
  mime: string;
  pages?: number;
}

export interface EntityRefMeta {
  object_type: string;
  object_id: string;
}

export interface DataMetaByType {
  Table: TableMeta;
  Raster: RasterMeta;
  Volume: VolumeMeta;
  Image2D: Image2DMeta;
  LabelMap: LabelMapMeta;
  Detections: DetectionsMeta;
  Geometry: GeometryMeta;
  TimeSeries: TimeSeriesMeta;
  Sequence: SequenceMeta;
  Structure: StructureMeta;
  Audio: AudioMeta;
  Document: DocumentMeta;
  EntityRef: EntityRefMeta;
}

/** A stored artifact: `id` is the sha256 of the file content. */
export interface DataRef<T extends DataTypeName = DataTypeName> {
  id: string;
  type: T;
  uri: string;
  meta: DataMetaByType[T];
  /** Block run that produced it, if any (provenance) */
  produced_by?: string;
}
