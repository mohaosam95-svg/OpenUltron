//! Open Ultron for Android. The HUD (frontend/) does the work; this shell adds
//! the phone's own speech recognizer and voice (VoicePlugin.kt), since Android's
//! WebView has no Web Speech API.

use tauri::plugin::{Builder, TauriPlugin};
use tauri::Runtime;

fn voice<R: Runtime>() -> TauriPlugin<R> {
    Builder::new("ultronvoice")
        .setup(|_app, _api| {
            #[cfg(target_os = "android")]
            _api.register_android_plugin("com.ultron.phone", "VoicePlugin")?;
            Ok(())
        })
        .build()
}

/// The phone's cloud-inference bridge for HTTPS providers a WebView cannot call directly.
fn brain<R: Runtime>() -> TauriPlugin<R> {
    Builder::new("ultronbrain")
        .setup(|_app, _api| {
            #[cfg(target_os = "android")]
            _api.register_android_plugin("com.ultron.phone", "BrainPlugin")?;
            Ok(())
        })
        .build()
}

/** Native Android screen sharing and accessibility-gated phone actions. */
fn phone_agent<R: Runtime>() -> TauriPlugin<R> {
    Builder::new("ultronphone")
        .setup(|_app, _api| {
            #[cfg(target_os = "android")]
            _api.register_android_plugin("com.ultron.phone", "PhoneAgentPlugin")?;
            Ok(())
        })
        .build()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(voice())
        .plugin(brain())
        .plugin(phone_agent())
        .run(tauri::generate_context!())
        .expect("error while running Ultron");
}
