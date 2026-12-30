document.getElementById("login").addEventListener("submit", async (event) => {
  event.preventDefault();
  const error = document.getElementById("error");
  error.textContent = "";
  try {
    const reply = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ passcode: document.getElementById("passcode").value }),
    });
    if (reply.ok) location.href = "/";
    else error.textContent = (await reply.json()).error;
  } catch {
    error.textContent = "Can't reach the server.";
  }
});
