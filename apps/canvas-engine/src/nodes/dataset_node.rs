//! Dataset-specific node behaviors and rendering hints.
//!
//! Extended node logic for the most common node type — dataset files
//! (CSV, image, PDF, etc.) dropped onto the canvas.

use super::CanvasNode;

/// File type categories for determining node appearance.
#[derive(Clone, Debug)]
pub enum DatasetCategory {
    Tabular,  // CSV, TSV, Excel
    Document, // PDF, Word, text
    Image,    // PNG, JPG, TIFF, etc.
    Audio,    // MP3, WAV, FLAC
    Video,    // MP4, AVI
    Archive,  // ZIP (potential plugin)
    Unknown,
}

impl DatasetCategory {
    /// Infer category from file extension.
    pub fn from_extension(ext: &str) -> Self {
        match ext.to_lowercase().as_str() {
            "csv" | "tsv" | "xlsx" | "xls" | "parquet" => DatasetCategory::Tabular,
            "pdf" | "doc" | "docx" | "txt" | "md" | "rtf" => DatasetCategory::Document,
            "png" | "jpg" | "jpeg" | "tiff" | "tif" | "bmp" | "gif" | "webp" | "svg" => {
                DatasetCategory::Image
            }
            "mp3" | "wav" | "flac" | "ogg" | "m4a" | "aac" => DatasetCategory::Audio,
            "mp4" | "avi" | "mkv" | "mov" | "webm" => DatasetCategory::Video,
            "zip" | "tar" | "gz" => DatasetCategory::Archive,
            _ => DatasetCategory::Unknown,
        }
    }

    /// Icon character for this category (displayed on the node).
    pub fn icon(&self) -> &str {
        match self {
            DatasetCategory::Tabular => "📊",
            DatasetCategory::Document => "📄",
            DatasetCategory::Image => "🖼️",
            DatasetCategory::Audio => "🎵",
            DatasetCategory::Video => "🎬",
            DatasetCategory::Archive => "📦",
            DatasetCategory::Unknown => "📁",
        }
    }
}

/// Create a dataset node from a file drop event.
pub fn create_dataset_node(
    id: String,
    filename: String,
    x: f32,
    y: f32,
) -> CanvasNode {
    // Truncate long filenames for display
    let display_label = if filename.len() > 28 {
        format!("{}…", &filename[..27])
    } else {
        filename.clone()
    };

    let node = CanvasNode::new(id, x, y, display_label, "dataset".to_string());

    // Infer the file extension for category
    let ext = filename
        .rsplit('.')
        .next()
        .unwrap_or("unknown");
    let _category = DatasetCategory::from_extension(ext);

    node
}
