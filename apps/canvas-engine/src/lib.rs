//! ARE Canvas Engine — Rust+wgpu infinite canvas compiled to WebAssembly.
//!
//! Entry points exposed via wasm-bindgen for the React frontend shell.
//! Supports both WebGPU and WebGL2 render paths (see render/pipeline.rs).

mod camera;
mod input;
mod nodes;
mod render;

use camera::Camera;
use input::InputHandler;
use nodes::{CanvasNode, NodeManager};
use render::Renderer;

use serde::{Deserialize, Serialize};
use std::cell::RefCell;
use std::rc::Rc;
use wasm_bindgen::prelude::*;
use web_sys::HtmlCanvasElement;

/// Shared application state accessible from JS callbacks.
struct AppState {
    renderer: Renderer,
    camera: Camera,
    input: InputHandler,
    node_manager: NodeManager,
    canvas_width: u32,
    canvas_height: u32,
    needs_redraw: bool,
    frame_count: u64,
}

/// The global app state, wrapped for use in closures.
thread_local! {
    static APP: RefCell<Option<AppState>> = RefCell::new(None);
}

/// Viewport state returned to the frontend as JSON.
#[derive(Serialize, Deserialize)]
pub struct ViewportState {
    pub camera_x: f32,
    pub camera_y: f32,
    pub zoom: f32,
    pub visible_node_count: u32,
    pub total_node_count: u32,
    pub fps: f32,
    pub backend: String,
}

/// Initialize the canvas engine on a given HTML canvas element.
///
/// This is the main entry point called from React's CanvasHost component.
/// It sets up the wgpu device/surface, render pipeline, and event listeners.
#[wasm_bindgen]
pub async fn init_canvas(canvas_id: &str) -> Result<(), JsValue> {
    // Set up panic hook for better error messages in console
    console_error_panic_hook::set_once();
    console_log::init_with_level(log::Level::Info).ok();

    log::info!("ARE Canvas Engine initializing on canvas '{}'", canvas_id);

    let window = web_sys::window().ok_or("no window")?;
    let document = window.document().ok_or("no document")?;
    let canvas = document
        .get_element_by_id(canvas_id)
        .ok_or_else(|| format!("canvas element '{}' not found", canvas_id))?
        .dyn_into::<HtmlCanvasElement>()
        .map_err(|_| "element is not a canvas")?;

    let width = canvas.client_width() as u32;
    let height = canvas.client_height() as u32;
    canvas.set_width(width);
    canvas.set_height(height);

    // Initialize the renderer (handles WebGPU vs WebGL2 selection)
    let renderer = Renderer::new(&canvas, width, height).await?;
    let backend_name = renderer.backend_name().to_string();

    log::info!(
        "Renderer initialized: {}x{}, backend: {}",
        width,
        height,
        backend_name
    );

    let camera = Camera::new(width as f32, height as f32);
    let input = InputHandler::new();
    let node_manager = NodeManager::new();

    let state = AppState {
        renderer,
        camera,
        input,
        node_manager,
        canvas_width: width,
        canvas_height: height,
        needs_redraw: true,
        frame_count: 0,
    };

    APP.with(|app| {
        *app.borrow_mut() = Some(state);
    });

    // Start the render loop
    start_render_loop();

    log::info!("ARE Canvas Engine ready");
    Ok(())
}

/// Resize the canvas when the window changes size.
#[wasm_bindgen]
pub fn resize_canvas(width: u32, height: u32) {
    APP.with(|app| {
        if let Some(state) = app.borrow_mut().as_mut() {
            state.canvas_width = width;
            state.canvas_height = height;
            state.camera.set_viewport(width as f32, height as f32);
            state.renderer.resize(width, height);
            state.needs_redraw = true;
        }
    });
}

/// Handle a mouse event from the frontend (move, down, up).
#[wasm_bindgen]
pub fn handle_mouse_event(event_type: &str, x: f32, y: f32, button: i32) {
    APP.with(|app| {
        if let Some(state) = app.borrow_mut().as_mut() {
            let canvas_pos = state.camera.screen_to_canvas(x, y);
            match event_type {
                "mousedown" => {
                    state.input.on_mouse_down(x, y, button);
                    // Check for node hit
                    if let Some(node_id) = state.node_manager.hit_test(canvas_pos.0, canvas_pos.1)
                    {
                        state.node_manager.select_node(&node_id);
                    } else {
                        state.node_manager.deselect_all();
                        state.input.start_pan(x, y);
                    }
                    state.needs_redraw = true;
                }
                "mousemove" => {
                    if state.input.is_panning() {
                        let (dx, dy) = state.input.get_pan_delta(x, y);
                        state.camera.pan(dx, dy);
                        state.needs_redraw = true;
                    } else if state.input.is_dragging() {
                        if let Some(selected_id) = state.node_manager.get_selected_id() {
                            let (cx, cy) = state.camera.screen_to_canvas(x, y);
                            state.node_manager.move_node(&selected_id, cx, cy);
                            state.needs_redraw = true;
                        }
                    }
                    state.input.on_mouse_move(x, y);
                }
                "mouseup" => {
                    state.input.on_mouse_up(x, y, button);
                    state.needs_redraw = true;
                }
                _ => {}
            }
        }
    });
}

/// Handle mouse wheel for zoom.
#[wasm_bindgen]
pub fn handle_wheel(delta_y: f32, mouse_x: f32, mouse_y: f32) {
    APP.with(|app| {
        if let Some(state) = app.borrow_mut().as_mut() {
            state.camera.zoom(delta_y, mouse_x, mouse_y);
            state.needs_redraw = true;
        }
    });
}

/// Add a node to the canvas at the given position.
/// Returns the node ID as a string.
#[wasm_bindgen]
pub fn add_node(id: &str, x: f32, y: f32, label: &str, node_type: &str) -> String {
    let node_id = id.to_string();
    APP.with(|app| {
        if let Some(state) = app.borrow_mut().as_mut() {
            let node = CanvasNode::new(
                node_id.clone(),
                x,
                y,
                label.to_string(),
                node_type.to_string(),
            );
            state.node_manager.add_node(node);
            state.needs_redraw = true;
        }
    });
    node_id
}

/// Remove a node from the canvas.
#[wasm_bindgen]
pub fn remove_node(id: &str) {
    APP.with(|app| {
        if let Some(state) = app.borrow_mut().as_mut() {
            state.node_manager.remove_node(id);
            state.needs_redraw = true;
        }
    });
}

/// Get the current viewport state as a JSON string.
#[wasm_bindgen]
pub fn get_viewport_state() -> String {
    APP.with(|app| {
        let app = app.borrow();
        if let Some(state) = app.as_ref() {
            let viewport = ViewportState {
                camera_x: state.camera.x(),
                camera_y: state.camera.y(),
                zoom: state.camera.zoom_level(),
                visible_node_count: state.node_manager.visible_count(&state.camera),
                total_node_count: state.node_manager.total_count(),
                fps: 0.0, // TODO: calculate from frame times
                backend: state.renderer.backend_name().to_string(),
            };
            serde_json::to_string(&viewport).unwrap_or_default()
        } else {
            "{}".to_string()
        }
    })
}

/// Start the requestAnimationFrame render loop.
fn start_render_loop() {
    let f: Rc<RefCell<Option<Closure<dyn FnMut()>>>> = Rc::new(RefCell::new(None));
    let g = f.clone();

    *g.borrow_mut() = Some(Closure::new(move || {
        APP.with(|app| {
            if let Some(state) = app.borrow_mut().as_mut() {
                if state.needs_redraw {
                    state.renderer.render(
                        &state.camera,
                        state.node_manager.get_visible_nodes(&state.camera),
                    );
                    state.needs_redraw = false;
                    state.frame_count += 1;
                }
                // Always keep redrawing for smooth camera animation
                if state.camera.is_animating() {
                    state.camera.update_animation();
                    state.needs_redraw = true;
                }
            }
        });

        // Schedule next frame
        if let Some(window) = web_sys::window() {
            let _ = window.request_animation_frame(
                f.borrow().as_ref().unwrap().as_ref().unchecked_ref(),
            );
        }
    }));

    // Kick off the first frame
    if let Some(window) = web_sys::window() {
        let _ = window.request_animation_frame(
            g.borrow().as_ref().unwrap().as_ref().unchecked_ref(),
        );
    }
}
