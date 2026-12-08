use crate::engine::{AppResult, Explain};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use serde::Deserialize;
use std::{
    fs,
    io::Read,
    path::{Path, PathBuf},
};
use tauri::{
    ipc::{InvokeBody, Request, Response},
    AppHandle, WebviewWindow,
};

const MAX_SIZE: usize = 100_000_000;

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Source {
    Path(PathBuf),
    Screenshot(u64),
    Result(String),
}

pub(crate) fn read_file(path: &Path) -> AppResult<Vec<u8>> {
    let file = fs::File::open(path).explain()?;
    let metadata = file.metadata().explain()?;
    if !metadata.is_file() || metadata.len() > MAX_SIZE as u64 {
        return Err("File must be at most 100 MB".into());
    }
    let mut bytes = Vec::with_capacity(metadata.len() as usize);
    file.take(MAX_SIZE as u64 + 1)
        .read_to_end(&mut bytes)
        .explain()?;
    if bytes.len() > MAX_SIZE {
        return Err("File exceeds 100 MB".into());
    }
    Ok(bytes)
}

#[tauri::command]
pub async fn vault_read(app: AppHandle, source: Source) -> AppResult<Response> {
    tauri::async_runtime::spawn_blocking(move || {
        let bytes = match source {
            Source::Path(path) => read_file(&path)?,
            Source::Result(id) => read_file(&crate::jobs::result_path(&app, &id)?)?,
            Source::Screenshot(id) => crate::screenshot_fan::read_screenshot(&app, id)?,
        };
        Ok(Response::new(bytes))
    })
    .await
    .explain()?
}

fn safe_name(name: &str) -> bool {
    let stem = name
        .split('.')
        .next()
        .unwrap_or("")
        .trim_end()
        .to_ascii_uppercase();
    let reserved = ["CON", "NUL", "AUX", "PRN", "CONIN$", "CONOUT$"].contains(&stem.as_str())
        || ["COM", "LPT"].iter().any(|prefix| {
            stem.strip_prefix(prefix).is_some_and(|s| {
                s.len() == 1 && s.as_bytes()[0].is_ascii_digit() || matches!(s, "¹" | "²" | "³")
            })
        });
    !name.is_empty()
        && name.len() <= 255
        && !reserved
        && !name.ends_with(['.', ' '])
        && !name.contains(['/', '\\', ':', '*', '?', '"', '<', '>', '|'])
        && !name.chars().any(char::is_control)
}

#[tauri::command]
pub async fn vault_receive(app: AppHandle, request: Request<'_>) -> AppResult<String> {
    let encoded = request
        .headers()
        .get("x-clippo-name")
        .ok_or("Missing name")?
        .to_str()
        .explain()?;
    let name = String::from_utf8(URL_SAFE_NO_PAD.decode(encoded).explain()?).explain()?;
    let InvokeBody::Raw(bytes) = request.body() else {
        return Err("Expected file bytes".into());
    };
    if !safe_name(&name) || bytes.len() > MAX_SIZE {
        return Err("Invalid file name or size".into());
    }
    let bytes = bytes.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let dir = tempfile::Builder::new()
            .prefix("job-vault-")
            .tempdir_in(crate::jobs::results(&app)?)
            .explain()?;
        let path = dir.path().join(name);
        fs::write(&path, bytes).explain()?;
        let id = dir
            .path()
            .file_name()
            .unwrap()
            .to_string_lossy()
            .into_owned();
        crate::jobs::register_download(&app, id.clone(), path)?;
        let _ = dir.keep();
        Ok(id)
    })
    .await
    .explain()?
}

#[tauri::command]
pub fn vault_drag(
    app: AppHandle,
    window: WebviewWindow,
    id: String,
    image: crate::screenshot_fan::CardDragImage,
) -> AppResult<()> {
    crate::screenshot_fan::drag_path(window, crate::jobs::result_path(&app, &id)?, image, ())
}
