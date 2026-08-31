//! Render module — WebGPU/WebGL2 render pipeline for the infinite canvas.
//!
//! Phase 1 MVP: Uses Canvas2D via web-sys for rapid development.
//! The architecture is designed so the rendering backend can be swapped
//! to a full wgpu GPU pipeline (instanced rendering, shaders) in Phase 8
//! without changing the public API.
//!
//! This approach lets us validate the canvas interaction model (pan, zoom,
//! drag-drop, node types) before investing in the shader pipeline.
//! The wgpu dependency is included and initialized for backend detection,
//! but actual drawing uses Canvas2D for Phase 1.

pub mod pipeline;
pub mod node_renderer;
pub mod edge_renderer;

use crate::camera::Camera;
use crate::nodes::CanvasNode;

use wasm_bindgen::prelude::*;
use web_sys::HtmlCanvasElement;

/// The renderer abstraction. Phase 1 uses Canvas2D; Phase 8 will swap in wgpu.
pub struct Renderer {
    canvas: HtmlCanvasElement,
    ctx: web_sys::CanvasRenderingContext2d,
    width: u32,
    height: u32,
    backend: RenderBackend,
    /// Grid pattern spacing
    grid_spacing: f32,
}

#[derive(Clone, Debug)]
pub enum RenderBackend {
    Canvas2D,  // Phase 1 MVP
    WebGPU,    // Phase 8 target
    WebGL2,    // Phase 8 fallback
}

impl Renderer {
    /// Create a new renderer for the given canvas element.
    ///
    /// Phase 1: Sets up Canvas2D rendering.
    /// Also probes for WebGPU availability and logs the result,
    /// so we know what the target machine supports.
    pub async fn new(
        canvas: &HtmlCanvasElement,
        width: u32,
        height: u32,
    ) -> Result<Self, JsValue> {
        // Probe for WebGPU support (informational in Phase 1)
        let backend = Self::detect_backend();
        log::info!("Detected GPU backend: {:?} (using Canvas2D for Phase 1 MVP)", backend);

        let ctx = canvas
            .get_context("2d")?
            .ok_or("failed to get 2D context")?
            .dyn_into::<web_sys::CanvasRenderingContext2d>()
            .map_err(|_| "not a 2D context")?;

        Ok(Self {
            canvas: canvas.clone(),
            ctx,
            width,
            height,
            backend,
            grid_spacing: 50.0,
        })
    }

    /// Detect the best available GPU backend.
    fn detect_backend() -> RenderBackend {
        let window = web_sys::window().unwrap();
        let navigator = window.navigator();

        // Check for WebGPU
        let has_webgpu = js_sys::Reflect::get(&navigator, &"gpu".into())
            .map(|v| !v.is_undefined() && !v.is_null())
            .unwrap_or(false);

        if has_webgpu {
            log::info!("WebGPU is available on this system");
            RenderBackend::WebGPU
        } else {
            log::info!("WebGPU not available — WebGL2 fallback would be used in Phase 8");
            RenderBackend::WebGL2
        }
    }

    pub fn backend_name(&self) -> &str {
        match self.backend {
            RenderBackend::Canvas2D => "Canvas2D (Phase 1 MVP)",
            RenderBackend::WebGPU => "Canvas2D (WebGPU available)",
            RenderBackend::WebGL2 => "Canvas2D (WebGL2 fallback)",
        }
    }

    pub fn resize(&mut self, width: u32, height: u32) {
        self.width = width;
        self.height = height;
        self.canvas.set_width(width);
        self.canvas.set_height(height);
    }

    /// Render one frame.
    pub fn render(&self, camera: &Camera, visible_nodes: Vec<&CanvasNode>) {
        let ctx = &self.ctx;
        let w = self.width as f64;
        let h = self.height as f64;

        // Clear
        ctx.set_fill_style_str("#0a0a0f");
        ctx.fill_rect(0.0, 0.0, w, h);

        // Save transform state
        ctx.save();

        // Apply camera transform
        let zoom = camera.zoom_level() as f64;
        let cam_x = camera.x() as f64;
        let cam_y = camera.y() as f64;

        ctx.translate(w / 2.0, h / 2.0).ok();
        ctx.scale(zoom, zoom).ok();
        ctx.translate(-cam_x, -cam_y).ok();

        // Draw grid
        self.draw_grid(ctx, camera);

        // Draw nodes
        for node in &visible_nodes {
            self.draw_node(ctx, node, camera.zoom_level());
        }

        ctx.restore();

        // Draw HUD (screen-space, not affected by camera)
        self.draw_hud(ctx, camera, visible_nodes.len());
    }

    /// Draw a dot grid background.
    fn draw_grid(&self, ctx: &web_sys::CanvasRenderingContext2d, camera: &Camera) {
        let (min_x, min_y, max_x, max_y) = camera.visible_rect();
        let spacing = self.grid_spacing;

        // Snap to grid
        let start_x = (min_x / spacing).floor() * spacing;
        let start_y = (min_y / spacing).floor() * spacing;

        let zoom = camera.zoom_level();
        let dot_size = (1.5 / zoom).max(0.5).min(3.0) as f64;

        // Adaptive grid: skip dots at very low zoom
        let step_mult = if zoom < 0.2 {
            4.0
        } else if zoom < 0.5 {
            2.0
        } else {
            1.0
        };

        let actual_spacing = spacing * step_mult;

        ctx.set_fill_style_str("rgba(255, 255, 255, 0.06)");

        let mut x = start_x;
        while x <= max_x {
            let mut y = start_y;
            while y <= max_y {
                ctx.fill_rect(x as f64 - dot_size / 2.0, y as f64 - dot_size / 2.0, dot_size, dot_size);
                y += actual_spacing;
            }
            x += actual_spacing;
        }
    }

    /// Draw a single node.
    fn draw_node(&self, ctx: &web_sys::CanvasRenderingContext2d, node: &CanvasNode, zoom: f32) {
        let x = node.x as f64;
        let y = node.y as f64;
        let w = node.width as f64;
        let h = node.height as f64;
        let r = 10.0_f64; // corner radius

        // Node background with glassmorphism effect
        let color = node.node_type.color();
        let bg_color = format!(
            "rgba({}, {}, {}, 0.15)",
            (color[0] * 255.0) as u8,
            (color[1] * 255.0) as u8,
            (color[2] * 255.0) as u8,
        );
        let border_color = if node.selected {
            "rgba(255, 255, 255, 0.9)".to_string()
        } else if node.skipped {
            "rgba(200, 180, 60, 0.5)".to_string()
        } else {
            format!(
                "rgba({}, {}, {}, 0.4)",
                (color[0] * 255.0) as u8,
                (color[1] * 255.0) as u8,
                (color[2] * 255.0) as u8,
            )
        };
        let accent_color = format!(
            "rgba({}, {}, {}, 0.8)",
            (color[0] * 255.0) as u8,
            (color[1] * 255.0) as u8,
            (color[2] * 255.0) as u8,
        );

        // Rounded rect path
        ctx.begin_path();
        ctx.move_to(x + r, y);
        ctx.line_to(x + w - r, y);
        ctx.arc(x + w - r, y + r, r, -std::f64::consts::FRAC_PI_2, 0.0).ok();
        ctx.line_to(x + w, y + h - r);
        ctx.arc(x + w - r, y + h - r, r, 0.0, std::f64::consts::FRAC_PI_2).ok();
        ctx.line_to(x + r, y + h);
        ctx.arc(x + r, y + h - r, r, std::f64::consts::FRAC_PI_2, std::f64::consts::PI).ok();
        ctx.line_to(x, y + r);
        ctx.arc(x + r, y + r, r, std::f64::consts::PI, 3.0 * std::f64::consts::FRAC_PI_2).ok();
        ctx.close_path();

        // Fill background
        ctx.set_fill_style_str(&bg_color);
        ctx.fill();

        // Border
        let border_width = if node.selected { 2.5 } else { 1.5 };
        ctx.set_stroke_style_str(&border_color);
        ctx.set_line_width(border_width);

        if node.skipped {
            // Dashed border for un-embedded nodes (§4A.1: "dashed border")
            let dashes = js_sys::Array::new();
            dashes.push(&JsValue::from(6.0));
            dashes.push(&JsValue::from(4.0));
            ctx.set_line_dash(&dashes).ok();
        }

        ctx.stroke();

        // Reset dash
        if node.skipped {
            ctx.set_line_dash(&js_sys::Array::new()).ok();
        }

        // Accent bar on the left edge
        ctx.set_fill_style_str(&accent_color);
        ctx.begin_path();
        ctx.move_to(x, y + r);
        ctx.arc(x + r, y + r, r, std::f64::consts::PI, 3.0 * std::f64::consts::FRAC_PI_2).ok();
        ctx.line_to(x + 4.0, y);
        ctx.line_to(x + 4.0, y + h);
        ctx.line_to(x + r, y + h);
        ctx.arc(x + r, y + h - r, r, std::f64::consts::FRAC_PI_2, std::f64::consts::PI).ok();
        ctx.close_path();
        ctx.fill();

        // Only draw text if zoomed in enough
        if zoom > 0.15 {
            // Label text
            let font_size = 13.0_f64;
            ctx.set_font(&format!("600 {}px 'Inter', 'Segoe UI', sans-serif", font_size));
            ctx.set_fill_style_str("rgba(255, 255, 255, 0.92)");
            ctx.set_text_baseline("middle");
            ctx.fill_text(&node.label, x + 14.0, y + h / 2.0 - 8.0).ok();

            // Type badge
            let type_label = match &node.node_type {
                super::nodes::NodeType::Dataset => "DATASET",
                super::nodes::NodeType::Transcript => "TRANSCRIPT",
                super::nodes::NodeType::AgentFlow => "AGENT FLOW",
                super::nodes::NodeType::Report => "REPORT",
                super::nodes::NodeType::Simulation => "SIMULATION",
                super::nodes::NodeType::KnowledgeBankRef => "REFERENCE",
                super::nodes::NodeType::Memo => "MEMO",
                super::nodes::NodeType::Custom(t) => t.as_str(),
            };
            ctx.set_font("500 9px 'Inter', 'Segoe UI', sans-serif");
            ctx.set_fill_style_str("rgba(255, 255, 255, 0.45)");
            ctx.fill_text(type_label, x + 14.0, y + h / 2.0 + 10.0).ok();

            // "Not analyzed" badge for skipped nodes (§4A.1)
            if node.skipped {
                ctx.set_font("500 8px 'Inter', 'Segoe UI', sans-serif");
                ctx.set_fill_style_str("rgba(200, 180, 60, 0.7)");
                ctx.fill_text("⚠ NOT ANALYZED", x + w - 90.0, y + 14.0).ok();
            }
        }

        // Selection glow
        if node.selected {
            ctx.set_shadow_color("rgba(100, 150, 255, 0.5)");
            ctx.set_shadow_blur(20.0);
            ctx.begin_path();
            ctx.move_to(x + r, y);
            ctx.line_to(x + w - r, y);
            ctx.arc(x + w - r, y + r, r, -std::f64::consts::FRAC_PI_2, 0.0).ok();
            ctx.line_to(x + w, y + h - r);
            ctx.arc(x + w - r, y + h - r, r, 0.0, std::f64::consts::FRAC_PI_2).ok();
            ctx.line_to(x + r, y + h);
            ctx.arc(x + r, y + h - r, r, std::f64::consts::FRAC_PI_2, std::f64::consts::PI).ok();
            ctx.line_to(x, y + r);
            ctx.arc(x + r, y + r, r, std::f64::consts::PI, 3.0 * std::f64::consts::FRAC_PI_2).ok();
            ctx.close_path();
            ctx.stroke();
            ctx.set_shadow_color("transparent");
            ctx.set_shadow_blur(0.0);
        }
    }

    /// Draw the HUD overlay (node count, zoom level, backend info).
    fn draw_hud(
        &self,
        ctx: &web_sys::CanvasRenderingContext2d,
        camera: &Camera,
        visible_count: usize,
    ) {
        let zoom_pct = (camera.zoom_level() * 100.0) as i32;

        ctx.set_font("500 11px 'Inter', 'Segoe UI', monospace");
        ctx.set_fill_style_str("rgba(255, 255, 255, 0.35)");
        ctx.set_text_baseline("bottom");

        let hud_text = format!(
            "{}%  |  {} nodes visible  |  {}",
            zoom_pct,
            visible_count,
            self.backend_name()
        );
        ctx.fill_text(&hud_text, 12.0, (self.height - 8) as f64).ok();
    }
}
