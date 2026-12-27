const vscode = require("vscode");

function origin(value) {
    const url = new URL(value);
    const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
    if ((!local && url.protocol !== "https:") || !["http:", "https:"].includes(url.protocol)
        || url.username || url.password || url.pathname !== "/" || url.search || url.hash) {
        throw new Error("Expected a local or HTTPS origin without credentials.");
    }
    return url.origin;
}

async function openBuilds(builds, automatic) {
    if (!vscode.workspace.isTrusted || !Array.isArray(builds) || builds.length !== 2) {
        throw new Error("Choose two builds in a trusted workspace.");
    }
    const urls = builds.map(build => origin(build.url));
    if (urls[0] === urls[1]) throw new Error("Choose two different builds.");
    if (automatic && urls.some(url => !["127.0.0.1", "localhost", "[::1]"].includes(new URL(url).hostname))) {
        const choice = await vscode.window.showInformationMessage(
            "Open both Testify builds in VS Code?", {modal: true, detail: urls.join("\n")}, "Open");
        if (choice !== "Open") throw new Error("Browser preview canceled.");
    }
    for (const url of urls) {
        await vscode.commands.executeCommand("workbench.action.browser.open", {url, reuseUrlFilter: url});
    }
}

async function handleRequest(payload) {
    if (Array.isArray(payload)) {
        await openBuilds(payload, true);
        return "opened";
    }
    if (payload.kind === "review-pages" && vscode.workspace.isTrusted) {
        if (!Array.isArray(payload.pages) || ![1, 2].includes(payload.pages.length)) {
            throw new Error("Select one or two builds.");
        }
        const urls = payload.pages.map(page => {
            const url = new URL(page.url);
            if (url.username || url.password || url.origin !== origin(page.origin)) {
                throw new Error("Page is outside the approved build.");
            }
            return page.url;
        });
        for (const url of urls) {
            await vscode.commands.executeCommand("workbench.action.browser.open", {url});
        }
        return "opened";
    }
    if (payload.kind === "review" && vscode.workspace.isTrusted) {
        const url = origin(payload.url);
        if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(url)) throw new Error("Expected a local review.");
        await vscode.commands.executeCommand("workbench.action.browser.open", {url});
        return "opened";
    }
    if (!vscode.workspace.isTrusted || typeof payload.message !== "string"
        || payload.message.length > 600) {
        throw new Error("Invalid Testify request.");
    }
    if (payload.kind === "notice") {
        void vscode.window.showInformationMessage(payload.message);
        return "shown";
    }
    if (payload.kind !== "approve") throw new Error("Unknown Testify request.");
    const answer = await vscode.window.showWarningMessage(
        "Testify needs your permission", {modal: true, detail: payload.message}, "Allow once");
    return answer === "Allow once" ? "approved" : "declined";
}

async function read(uri) {
    return JSON.parse(Buffer.from(await vscode.workspace.fs.readFile(uri)).toString("utf8"));
}

function activate(context) {
    context.subscriptions.push(vscode.commands.registerCommand("testify.preview", () => {
        const terminal = vscode.window.createTerminal({
            name: "Testify preview",
            cwd: vscode.workspace.workspaceFolders?.[0]?.uri
        });
        terminal.show(true);
        terminal.sendText("python -m qa_engine.cli preview");
    }));
    context.subscriptions.push(vscode.commands.registerCommand("testify.openBuilds", async () => {
        const selection = await vscode.window.showOpenDialog({
            title: "Select the Testify environment.json file", filters: {"Testify environment": ["json"]},
            canSelectMany: false
        });
        if (!selection) return;
        try {
            await openBuilds(await read(selection[0]), false);
        } catch (error) {
            vscode.window.showErrorMessage(error.message);
        }
    }));
    const watcher = vscode.workspace.createFileSystemWatcher("**/.testify-tabs-*.json", false, true, true);
    context.subscriptions.push(watcher, watcher.onDidCreate(async uri => {
        if (uri.scheme !== "file" || !/\/\.testify-tabs-[a-f0-9]{32}\.json$/.test(uri.path)) return;
        const reply = uri.with({path: uri.path + ".result"});
        let message = "opened";
        try {
            const stat = await vscode.workspace.fs.stat(uri);
            if (stat.size > 4096 || Date.now() - stat.mtime > 10000 || stat.type !== vscode.FileType.File) return;
            message = await handleRequest(await read(uri));
        } catch (error) {
            message = error.message;
        }
        try {
            await vscode.workspace.fs.stat(uri);
            await vscode.workspace.fs.writeFile(reply, Buffer.from(message));
        } catch {
            // The caller may have already timed out and removed its request.
        }
    }));
}

module.exports = {activate};
