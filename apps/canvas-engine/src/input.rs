//! Input handling — translates browser mouse/keyboard events to canvas actions.

/// Tracks mouse state for pan/drag interactions.
pub struct InputHandler {
    /// Current mouse position in screen pixels
    mouse_x: f32,
    mouse_y: f32,
    /// Previous mouse position (for computing deltas)
    prev_x: f32,
    prev_y: f32,
    /// Whether the left mouse button is down
    left_down: bool,
    /// Whether we're currently panning the canvas (middle-click or space+left)
    panning: bool,
    /// Whether we're dragging a node
    dragging: bool,
}

impl InputHandler {
    pub fn new() -> Self {
        Self {
            mouse_x: 0.0,
            mouse_y: 0.0,
            prev_x: 0.0,
            prev_y: 0.0,
            left_down: false,
            panning: false,
            dragging: false,
        }
    }

    pub fn on_mouse_down(&mut self, x: f32, y: f32, button: i32) {
        self.mouse_x = x;
        self.mouse_y = y;
        self.prev_x = x;
        self.prev_y = y;

        match button {
            0 => {
                // Left click
                self.left_down = true;
            }
            1 => {
                // Middle click — always pan
                self.panning = true;
            }
            _ => {}
        }
    }

    pub fn on_mouse_move(&mut self, x: f32, y: f32) {
        self.prev_x = self.mouse_x;
        self.prev_y = self.mouse_y;
        self.mouse_x = x;
        self.mouse_y = y;
    }

    pub fn on_mouse_up(&mut self, _x: f32, _y: f32, button: i32) {
        match button {
            0 => {
                self.left_down = false;
                self.dragging = false;
            }
            1 => {
                self.panning = false;
            }
            _ => {}
        }
        self.panning = false;
        self.dragging = false;
    }

    /// Start a pan gesture (called when clicking on empty canvas).
    pub fn start_pan(&mut self, x: f32, y: f32) {
        self.panning = true;
        self.prev_x = x;
        self.prev_y = y;
    }

    /// Start dragging a node.
    pub fn start_drag(&mut self) {
        self.dragging = true;
        self.panning = false;
    }

    /// Get the pan delta since the last mouse move.
    pub fn get_pan_delta(&self, current_x: f32, current_y: f32) -> (f32, f32) {
        (current_x - self.prev_x, current_y - self.prev_y)
    }

    pub fn is_panning(&self) -> bool {
        self.panning
    }

    pub fn is_dragging(&self) -> bool {
        self.dragging
    }

    pub fn mouse_position(&self) -> (f32, f32) {
        (self.mouse_x, self.mouse_y)
    }
}
