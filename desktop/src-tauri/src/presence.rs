//! Discord status ("rich presence") over Discord's local IPC pipe.
//!
//! Nothing goes over the network from PokeLab: the Discord app running on the
//! same PC reads the status from a named pipe (Windows) or a Unix socket. If
//! Discord is not running, every update is a quiet no-op and we retry later.
//!
//! The window decides *what* to show (it knows the screen and the training) and
//! calls `discord_presence` whenever that changes, including the 15 s rotation.
//! This side only connects, keeps the latest wish, and spaces updates out:
//! Discord accepts about 5 updates per 20 s, so we send at most one every 4 s
//! and always the newest one.

use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use discord_rich_presence::{activity, DiscordIpc, DiscordIpcClient};
use serde::Deserialize;

/// The Discord application "PokeLab" (discord.com/developers). Its name is the
/// first line of the status. The ID is public (every client sends it); override
/// at build time with POKELAB_DISCORD_APP_ID or at run time with the
/// environment variable of the same name.
const APP_ID: &str = match option_env!("POKELAB_DISCORD_APP_ID") {
    Some(id) => id,
    None => "1580318701217910796",
};

const MIN_GAP: Duration = Duration::from_secs(4);
const RETRY: Duration = Duration::from_secs(20);

#[derive(Deserialize, Clone, PartialEq, Debug, Default)]
pub struct Status {
    pub details: Option<String>,
    pub state: Option<String>,
    pub large_image: Option<String>,
    pub large_text: Option<String>,
    pub small_image: Option<String>,
    pub small_text: Option<String>,
    /// Unix time in milliseconds; Discord then counts up "elapsed" by itself.
    pub start: Option<i64>,
}

#[derive(Default)]
struct Wish {
    /// None = clear the status (switched off, or nothing to show).
    status: Option<Status>,
    serial: u64,
}

#[derive(Default, Clone)]
pub struct Presence {
    inner: Arc<(Mutex<Wish>, Condvar)>,
}

fn app_id() -> Option<String> {
    let id = std::env::var("POKELAB_DISCORD_APP_ID").unwrap_or_else(|_| APP_ID.to_string());
    let id = id.trim().to_string();
    (!id.is_empty() && id.chars().all(|c| c.is_ascii_digit())).then_some(id)
}

fn clip(s: &str) -> String {
    // Discord wants 2..=128 characters per text field.
    let mut t: String = s.chars().take(128).collect();
    while t.chars().count() < 2 {
        t.push(' ');
    }
    t
}

fn send(client: &mut DiscordIpcClient, st: &Option<Status>) -> bool {
    let Some(st) = st else {
        return client.clear_activity().is_ok();
    };
    let details = st.details.as_deref().map(clip);
    let state = st.state.as_deref().map(clip);
    let large_text = st.large_text.as_deref().map(clip);
    let small_text = st.small_text.as_deref().map(clip);
    let mut a = activity::Activity::new();
    if let Some(d) = details.as_deref() {
        a = a.details(d);
    }
    if let Some(s) = state.as_deref() {
        a = a.state(s);
    }
    let mut assets = activity::Assets::new();
    if let Some(i) = st.large_image.as_deref() {
        assets = assets.large_image(i);
    }
    if let Some(t) = large_text.as_deref() {
        assets = assets.large_text(t);
    }
    if let Some(i) = st.small_image.as_deref() {
        assets = assets.small_image(i);
    }
    if let Some(t) = small_text.as_deref() {
        assets = assets.small_text(t);
    }
    a = a.assets(assets);
    if let Some(ms) = st.start {
        a = a.timestamps(activity::Timestamps::new().start(ms));
    }
    client.set_activity(a).is_ok()
}

impl Presence {
    pub fn start(&self) {
        let Some(id) = app_id() else {
            return; // no Discord application configured: feature stays silent
        };
        let inner = self.inner.clone();
        thread::Builder::new()
            .name("discord-presence".into())
            .spawn(move || {
                let (lock, cv) = &*inner;
                let mut client: Option<DiscordIpcClient> = None;
                let mut sent_serial = 0u64;
                let mut last_send = Instant::now() - MIN_GAP;
                let mut next_try = Instant::now();
                loop {
                    let (status, serial) = {
                        let mut w = lock.lock().unwrap();
                        while w.serial == sent_serial {
                            let (g, _) = cv.wait_timeout(w, Duration::from_secs(30)).unwrap();
                            w = g;
                        }
                        (w.status.clone(), w.serial)
                    };
                    let since = last_send.elapsed();
                    if since < MIN_GAP {
                        thread::sleep(MIN_GAP - since);
                        continue; // pick up whatever is newest by now
                    }
                    if client.is_none() {
                        if status.is_none() {
                            sent_serial = serial; // nothing shown, nothing to clear
                            continue;
                        }
                        if Instant::now() < next_try {
                            thread::sleep(next_try - Instant::now());
                            continue;
                        }
                        let mut c = DiscordIpcClient::new(&id);
                        if c.connect().is_ok() {
                            client = Some(c);
                        } else {
                            next_try = Instant::now() + RETRY;
                            continue;
                        }
                    }
                    let c = client.as_mut().unwrap();
                    last_send = Instant::now();
                    if send(c, &status) {
                        sent_serial = serial;
                    } else {
                        let _ = c.close();
                        client = None; // Discord closed; reconnect later
                        next_try = Instant::now() + RETRY;
                    }
                }
            })
            .ok();
    }

    pub fn set(&self, status: Option<Status>) {
        let (lock, cv) = &*self.inner;
        let mut w = lock.lock().unwrap();
        if w.status != status {
            w.status = status;
            w.serial += 1;
            cv.notify_all();
        }
    }
}

#[tauri::command]
pub fn discord_presence(state: tauri::State<'_, Presence>, status: Option<Status>) {
    state.set(status);
}

#[tauri::command]
pub fn discord_available() -> bool {
    app_id().is_some()
}
