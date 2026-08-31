//! Camera module — manages pan/zoom state for the infinite canvas.
//!
//! Converts between screen coordinates (pixels) and canvas coordinates
//! (world space). Supports smooth zoom animation centered on the cursor.

/// Camera state for the infinite canvas viewport.
pub struct Camera {
    /// Camera position in canvas space (center of viewport)
    x: f32,
    y: f32,
    /// Current zoom level (1.0 = 100%)
    zoom: f32,
    /// Viewport dimensions in screen pixels
    viewport_width: f32,
    viewport_height: f32,
    /// Zoom limits
    min_zoom: f32,
    max_zoom: f32,
    /// Animation state
    target_zoom: f32,
    target_x: f32,
    target_y: f32,
    animating: bool,
    /// Smoothing factor (0-1, higher = faster)
    lerp_factor: f32,
}

impl Camera {
    pub fn new(viewport_width: f32, viewport_height: f32) -> Self {
        Self {
            x: 0.0,
            y: 0.0,
            zoom: 1.0,
            viewport_width,
            viewport_height,
            min_zoom: 0.05,
            max_zoom: 10.0,
            target_zoom: 1.0,
            target_x: 0.0,
            target_y: 0.0,
            animating: false,
            lerp_factor: 0.15,
        }
    }

    /// Pan the camera by screen-space delta.
    pub fn pan(&mut self, dx: f32, dy: f32) {
        self.x -= dx / self.zoom;
        self.y -= dy / self.zoom;
        self.target_x = self.x;
        self.target_y = self.y;
    }

    /// Zoom the camera, centered on the given screen position.
    pub fn zoom(&mut self, delta_y: f32, mouse_x: f32, mouse_y: f32) {
        let zoom_factor = if delta_y > 0.0 { 0.9 } else { 1.1 };
        let new_zoom = (self.zoom * zoom_factor).clamp(self.min_zoom, self.max_zoom);

        // Zoom toward the mouse cursor position
        let (canvas_x, canvas_y) = self.screen_to_canvas(mouse_x, mouse_y);

        self.target_zoom = new_zoom;

        // Adjust camera position so the point under the cursor stays fixed
        self.target_x = canvas_x - (mouse_x - self.viewport_width / 2.0) / new_zoom;
        self.target_y = canvas_y - (mouse_y - self.viewport_height / 2.0) / new_zoom;

        self.animating = true;
    }

    /// Convert screen coordinates to canvas (world) coordinates.
    pub fn screen_to_canvas(&self, screen_x: f32, screen_y: f32) -> (f32, f32) {
        let canvas_x = self.x + (screen_x - self.viewport_width / 2.0) / self.zoom;
        let canvas_y = self.y + (screen_y - self.viewport_height / 2.0) / self.zoom;
        (canvas_x, canvas_y)
    }

    /// Convert canvas coordinates to screen coordinates.
    pub fn canvas_to_screen(&self, canvas_x: f32, canvas_y: f32) -> (f32, f32) {
        let screen_x = (canvas_x - self.x) * self.zoom + self.viewport_width / 2.0;
        let screen_y = (canvas_y - self.y) * self.zoom + self.viewport_height / 2.0;
        (screen_x, screen_y)
    }

    /// Update the viewport dimensions (on window resize).
    pub fn set_viewport(&mut self, width: f32, height: f32) {
        self.viewport_width = width;
        self.viewport_height = height;
    }

    /// Update animation state (called each frame).
    pub fn update_animation(&mut self) {
        if !self.animating {
            return;
        }

        let t = self.lerp_factor;
        self.zoom = lerp(self.zoom, self.target_zoom, t);
        self.x = lerp(self.x, self.target_x, t);
        self.y = lerp(self.y, self.target_y, t);

        // Stop animating when close enough
        let zoom_diff = (self.zoom - self.target_zoom).abs();
        let pos_diff = (self.x - self.target_x).abs() + (self.y - self.target_y).abs();
        if zoom_diff < 0.001 && pos_diff < 0.01 {
            self.zoom = self.target_zoom;
            self.x = self.target_x;
            self.y = self.target_y;
            self.animating = false;
        }
    }

    pub fn is_animating(&self) -> bool {
        self.animating
    }

    pub fn x(&self) -> f32 {
        self.x
    }

    pub fn y(&self) -> f32 {
        self.y
    }

    pub fn zoom_level(&self) -> f32 {
        self.zoom
    }

    /// Get the visible rect in canvas coordinates: (min_x, min_y, max_x, max_y).
    pub fn visible_rect(&self) -> (f32, f32, f32, f32) {
        let half_w = self.viewport_width / (2.0 * self.zoom);
        let half_h = self.viewport_height / (2.0 * self.zoom);
        (
            self.x - half_w,
            self.y - half_h,
            self.x + half_w,
            self.y + half_h,
        )
    }

    /// Build the view-projection matrix for the GPU.
    /// Returns a column-major 4x4 matrix as [f32; 16].
    pub fn view_projection_matrix(&self) -> [f32; 16] {
        // Orthographic projection mapping canvas space to NDC (-1..1)
        let half_w = self.viewport_width / (2.0 * self.zoom);
        let half_h = self.viewport_height / (2.0 * self.zoom);

        let left = self.x - half_w;
        let right = self.x + half_w;
        let top = self.y - half_h;
        let bottom = self.y + half_h;

        // Column-major orthographic projection matrix
        let w = right - left;
        let h = bottom - top;

        [
            2.0 / w,
            0.0,
            0.0,
            0.0,
            0.0,
            -2.0 / h, // Flip Y for screen coordinates
            0.0,
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
            -(right + left) / w,
            (bottom + top) / h,
            0.0,
            1.0,
        ]
    }
}

/// Linear interpolation helper.
fn lerp(a: f32, b: f32, t: f32) -> f32 {
    a + (b - a) * t
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_screen_to_canvas_identity() {
        let cam = Camera::new(800.0, 600.0);
        // Center of screen should be at camera position (0, 0)
        let (cx, cy) = cam.screen_to_canvas(400.0, 300.0);
        assert!((cx).abs() < 0.001);
        assert!((cy).abs() < 0.001);
    }

    #[test]
    fn test_screen_canvas_roundtrip() {
        let mut cam = Camera::new(800.0, 600.0);
        cam.x = 100.0;
        cam.y = -50.0;
        cam.zoom = 2.0;

        let (cx, cy) = cam.screen_to_canvas(200.0, 150.0);
        let (sx, sy) = cam.canvas_to_screen(cx, cy);
        assert!((sx - 200.0).abs() < 0.001);
        assert!((sy - 150.0).abs() < 0.001);
    }

    #[test]
    fn test_zoom_clamp() {
        let mut cam = Camera::new(800.0, 600.0);
        // Zoom way in
        for _ in 0..100 {
            cam.zoom(
                -1.0, // scroll up = zoom in
                400.0, 300.0,
            );
            cam.zoom = cam.target_zoom; // Skip animation
        }
        assert!(cam.zoom <= cam.max_zoom);

        // Zoom way out
        for _ in 0..200 {
            cam.zoom(1.0, 400.0, 300.0);
            cam.zoom = cam.target_zoom;
        }
        assert!(cam.zoom >= cam.min_zoom);
    }
}
