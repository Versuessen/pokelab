pub mod backend;
pub mod presence;

use tauri::Manager;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_notification::init())
        .manage(backend::Backend::default())
        .manage(presence::Presence::default())
        .setup(|app| {
            backend::start(app.handle().clone());
            app.state::<presence::Presence>().start();
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            backend::backend_info,
            backend::backend_restart,
            backend::api_request,
            presence::discord_presence,
            presence::discord_available,
        ])
        .build(tauri::generate_context!())
        .expect("error while building PokeLab");

    app.run(|handle, event| {
        if let tauri::RunEvent::Exit = event {
            handle.state::<backend::Backend>().shutdown();
        }
    });
}
