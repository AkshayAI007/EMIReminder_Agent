const $ = (id) => document.getElementById(id);
const url = `/api/links/${encodeURIComponent(location.pathname.split("/").pop())}`;

async function call(path, options) {
  const response = await fetch(path, { ...options, signal: AbortSignal.timeout(8000) });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "Something went wrong.");
  return body;
}

function show(status) {
  $("pay").hidden = status === "paid";
  $("status").textContent = status === "paid" ? "Demo payment complete" : "";
  $("status").classList.toggle("payment-success", status === "paid");
}

try {
  const link = await call(url);
  $("who").textContent = `For ${link.customer}`;
  $("amount").textContent = `₹${Number(link.amount).toLocaleString("en-IN")}`;
  show(link.status);
} catch (error) {
  $("status").textContent = error.message;
}

$("pay").addEventListener("click", async () => {
  $("pay").disabled = true;
  $("pay").textContent = "Completing payment…";
  try {
    show((await call(`${url}/pay`, { method: "POST" })).status);
  } catch (error) {
    $("status").textContent = error.message;
    $("pay").disabled = false;
    $("pay").textContent = "Try demo payment again";
  }
});
