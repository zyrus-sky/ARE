//! Node types and management for the ARE infinite canvas.
//!
//! Defines the data model for canvas nodes (datasets, transcripts,
//! agent flows, reports, etc.) and handles hit testing, selection,
//! and spatial queries.

pub mod dataset_node;

use crate::camera::Camera;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

/// Supported node types on the canvas.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub enum NodeType {
    Dataset,
    Transcript,
    AgentFlow,
    Report,
    Simulation,
    KnowledgeBankRef,
    Memo,
    Custom(String),
}

impl NodeType {
    pub fn from_str(s: &str) -> Self {
        match s {
            "dataset" => NodeType::Dataset,
            "transcript" => NodeType::Transcript,
            "agent_flow" => NodeType::AgentFlow,
            "report" => NodeType::Report,
            "simulation" => NodeType::Simulation,
            "knowledge_bank_ref" => NodeType::KnowledgeBankRef,
            "memo" => NodeType::Memo,
            other => NodeType::Custom(other.to_string()),
        }
    }

    /// Get the display color for this node type (RGBA).
    pub fn color(&self) -> [f32; 4] {
        match self {
            NodeType::Dataset => [0.22, 0.58, 0.96, 1.0],          // Blue
            NodeType::Transcript => [0.58, 0.22, 0.96, 1.0],       // Purple
            NodeType::AgentFlow => [0.96, 0.58, 0.22, 1.0],        // Orange
            NodeType::Report => [0.22, 0.82, 0.58, 1.0],           // Green
            NodeType::Simulation => [0.96, 0.22, 0.58, 1.0],       // Pink
            NodeType::KnowledgeBankRef => [0.82, 0.76, 0.22, 1.0], // Gold
            NodeType::Memo => [0.70, 0.70, 0.70, 1.0],             // Gray
            NodeType::Custom(_) => [0.50, 0.50, 0.80, 1.0],        // Slate blue
        }
    }
}

/// A node on the infinite canvas.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CanvasNode {
    pub id: String,
    pub node_type: NodeType,
    pub label: String,
    pub x: f32,
    pub y: f32,
    pub width: f32,
    pub height: f32,
    pub selected: bool,
    pub embedded: bool,
    pub skipped: bool,
}

impl CanvasNode {
    pub fn new(id: String, x: f32, y: f32, label: String, node_type_str: String) -> Self {
        let node_type = NodeType::from_str(&node_type_str);

        // Default dimensions based on type
        let (width, height) = match &node_type {
            NodeType::Memo => (160.0, 100.0),
            NodeType::KnowledgeBankRef => (180.0, 60.0),
            _ => (200.0, 80.0),
        };

        Self {
            id,
            node_type,
            label,
            x,
            y,
            width,
            height,
            selected: false,
            embedded: false,
            skipped: false,
        }
    }

    /// Check if a point (in canvas coords) is inside this node.
    pub fn contains_point(&self, px: f32, py: f32) -> bool {
        px >= self.x
            && px <= self.x + self.width
            && py >= self.y
            && py <= self.y + self.height
    }

    /// Get the GPU instance data for this node.
    pub fn instance_data(&self) -> NodeInstance {
        let color = self.node_type.color();
        let border = if self.selected {
            [1.0, 1.0, 1.0, 1.0] // White border when selected
        } else if self.skipped {
            [0.7, 0.7, 0.3, 0.6] // Dashed-style yellow border for un-embedded
        } else {
            [color[0] * 0.7, color[1] * 0.7, color[2] * 0.7, 0.8]
        };

        NodeInstance {
            position: [self.x, self.y],
            size: [self.width, self.height],
            color,
            border_color: border,
            corner_radius: 8.0,
            flags: if self.selected { 1 } else { 0 }
                | if self.skipped { 2 } else { 0 },
        }
    }
}

/// GPU instance data for a single node (sent to the vertex shader).
#[repr(C)]
#[derive(Clone, Copy, Debug, bytemuck::Pod, bytemuck::Zeroable)]
pub struct NodeInstance {
    pub position: [f32; 2],
    pub size: [f32; 2],
    pub color: [f32; 4],
    pub border_color: [f32; 4],
    pub corner_radius: f32,
    pub flags: u32,
    // Padding to align to 16 bytes
}

/// Manages all nodes on the canvas.
pub struct NodeManager {
    nodes: HashMap<String, CanvasNode>,
    selected_id: Option<String>,
    /// Insertion order for consistent rendering
    order: Vec<String>,
}

impl NodeManager {
    pub fn new() -> Self {
        Self {
            nodes: HashMap::new(),
            selected_id: None,
            order: Vec::new(),
        }
    }

    pub fn add_node(&mut self, node: CanvasNode) {
        let id = node.id.clone();
        self.nodes.insert(id.clone(), node);
        self.order.push(id);
    }

    pub fn remove_node(&mut self, id: &str) {
        self.nodes.remove(id);
        self.order.retain(|i| i != id);
        if self.selected_id.as_deref() == Some(id) {
            self.selected_id = None;
        }
    }

    pub fn move_node(&mut self, id: &str, x: f32, y: f32) {
        if let Some(node) = self.nodes.get_mut(id) {
            // Center on the cursor
            node.x = x - node.width / 2.0;
            node.y = y - node.height / 2.0;
        }
    }

    pub fn select_node(&mut self, id: &str) {
        // Deselect previous
        if let Some(prev_id) = &self.selected_id {
            if let Some(prev) = self.nodes.get_mut(prev_id) {
                prev.selected = false;
            }
        }
        // Select new
        if let Some(node) = self.nodes.get_mut(id) {
            node.selected = true;
            self.selected_id = Some(id.to_string());
        }
    }

    pub fn deselect_all(&mut self) {
        if let Some(prev_id) = &self.selected_id {
            if let Some(prev) = self.nodes.get_mut(prev_id) {
                prev.selected = false;
            }
        }
        self.selected_id = None;
    }

    pub fn get_selected_id(&self) -> Option<String> {
        self.selected_id.clone()
    }

    /// Hit test: find the topmost node containing the given canvas point.
    pub fn hit_test(&self, x: f32, y: f32) -> Option<String> {
        // Iterate in reverse order (topmost first)
        for id in self.order.iter().rev() {
            if let Some(node) = self.nodes.get(id) {
                if node.contains_point(x, y) {
                    return Some(id.clone());
                }
            }
        }
        None
    }

    /// Get nodes visible in the current camera viewport.
    /// Phase 1: simple AABB check. Phase 8 will add quadtree spatial index.
    pub fn get_visible_nodes(&self, camera: &Camera) -> Vec<&CanvasNode> {
        let (min_x, min_y, max_x, max_y) = camera.visible_rect();
        // Add margin for nodes partially on screen
        let margin = 300.0;
        self.order
            .iter()
            .filter_map(|id| {
                let node = self.nodes.get(id)?;
                if node.x + node.width >= min_x - margin
                    && node.x <= max_x + margin
                    && node.y + node.height >= min_y - margin
                    && node.y <= max_y + margin
                {
                    Some(node)
                } else {
                    None
                }
            })
            .collect()
    }

    pub fn visible_count(&self, camera: &Camera) -> u32 {
        self.get_visible_nodes(camera).len() as u32
    }

    pub fn total_count(&self) -> u32 {
        self.nodes.len() as u32
    }
}
