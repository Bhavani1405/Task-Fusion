function initBoard(boardId) {
  const socket = io();
  socket.emit("join_board", { board_id: boardId });

  // 🔁 Real-time Board Refresh
  socket.on("refresh_board", (data) => {
    if (!data.board_id || data.board_id === boardId) {
      console.log("🔄 Refreshing board...");
      location.reload();
    }
  });

  socket.on("card_moved", (data) => {
    if (data.board_id === boardId) {
      console.log("🔄 Card moved, updating...");
      location.reload();
    }
  });

  // ---------- DRAG & DROP ----------
  let draggedCard = null;

  window.dragCard = function (e) {
    draggedCard = e.target;
    e.dataTransfer.setData("text/plain", e.target.id);
    e.target.style.opacity = "0.5";
  };

  window.allowDrop = function (e) {
    e.preventDefault();
  };

  window.dropCard = function (e) {
    e.preventDefault();
    const targetList = e.currentTarget;
    const cardId = e.dataTransfer.getData("text/plain");
    const newListId = targetList.getAttribute("data-list-id");
    const card = document.getElementById(cardId);

    if (card && newListId) {
      targetList.appendChild(card);
      card.style.opacity = "1";
      const cards = Array.from(targetList.querySelectorAll(".kanban-card"));
      const orderedIds = cards.map((c) => c.dataset.cardId);

      fetch(`/move_card/${card.dataset.cardId}/${newListId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ordered_ids: orderedIds }),
      })
        .then((res) => res.json())
        .then((data) => console.log("✅ Move success:", data))
        .catch((err) => console.error("Move error:", err));
    }
  };

  document.addEventListener("dragend", () => {
    if (draggedCard) draggedCard.style.opacity = "1";
  });

  // ---------- VOICE INPUT ----------
  let recognition = null;

  window.startVoiceInput = function (listId) {
    try {
      const SpeechRecognition =
        window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SpeechRecognition) {
        alert("🎤 Your browser does not support voice input. Please use Chrome.");
        return;
      }

      // Stop any active session before starting a new one
      if (recognition) {
        recognition.abort();
        recognition = null;
      }

      recognition = new SpeechRecognition();
      recognition.lang = "en-US";
      recognition.interimResults = false;
      recognition.maxAlternatives = 1;

      recognition.start();
      alert("🎙️ Speak your task title now...");

      recognition.onresult = function (event) {
        const text = event.results[0][0].transcript.trim();
        console.log("🗣️ Recognized:", text);
        if (text) addCardFromVoice(listId, text);
      };

      recognition.onerror = function (event) {
        console.error("❌ Voice recognition error:", event.error);
        alert("⚠️ Voice recognition error: " + event.error);
        recognition = null;
      };

      recognition.onend = function () {
        console.log("🎤 Voice recognition ended.");
        recognition = null;
      };
    } catch (err) {
      console.error("SpeechRecognition not supported:", err);
      alert("⚠️ Voice recognition is not supported on this browser.");
    }
  };

  // Add card automatically from voice recognition
  function addCardFromVoice(listId, title) {
    fetch(`/add_card/${listId}`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ card_title: title, card_description: "Added by voice" }),
    })
      .then((r) => {
        if (r.ok) {
          console.log("✅ Card added via voice");
          alert("✅ Task added: " + title);
          location.reload();
        } else {
          alert("❌ Failed to add task. Try again.");
        }
      })
      .catch((err) => {
        console.error("Add card error:", err);
        alert("⚠️ Error adding card from voice input.");
      });
  }

  // ---------- SMART TASK SUGGESTIONS ----------
  const suggestBtn = document.getElementById("suggestBtn");
  const suggestionsBox = document.getElementById("suggestionsBox");

  if (suggestBtn) {
    suggestBtn.addEventListener("click", async () => {
      try {
        suggestBtn.disabled = true;
        suggestBtn.innerHTML = "⏳ Getting Smart Suggestions...";
        suggestionsBox.innerHTML = "<p class='text-info'>Fetching ideas...</p>";

        const res = await fetch(`/suggest_tasks/${boardId}`);
        const data = await res.json();

        if (data.suggestions) {
          suggestionsBox.innerHTML = `
            <div class="alert alert-info mt-3 text-start shadow-sm">
              <h6 class="fw-bold mb-2">💡 Smart Suggestions for <span class="text-primary">${data.board}</span></h6>
              <ul class="list-unstyled mb-0">
                ${data.suggestions
                  .map(
                    (s) => `
                      <li class="d-flex justify-content-between align-items-center border-bottom py-1">
                        <span>${s}</span>
                        <button class="btn btn-sm btn-success" onclick="addSuggestedTask('${s.replace(/'/g, "\\'")}', ${boardId})">Add</button>
                      </li>`
                  )
                  .join("")}
              </ul>
            </div>`;
        } else {
          suggestionsBox.innerHTML = "<p class='text-danger'>⚠️ No AI suggestions available.</p>";
        }
      } catch (err) {
        console.error("Suggestion fetch error:", err);
        suggestionsBox.innerHTML = "<p class='text-danger'>❌ Error fetching suggestions.</p>";
      } finally {
        suggestBtn.disabled = false;
        suggestBtn.innerHTML = "✨ Get Smart Task Suggestions";
      }
    });
  }

  // Add suggested task directly
  window.addSuggestedTask = async function (title, boardId) {
    try {
      const res = await fetch(`/add_suggested_task/${boardId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title }),
      });

      const data = await res.json();
      if (data.message) {
        alert("✅ " + data.message);
        location.reload();
      } else {
        alert("⚠️ Could not add the task. Try again.");
      }
    } catch (err) {
      console.error("Error adding suggested task:", err);
      alert("❌ Error adding suggested task.");
    }
  };

  // ---------- LEAVE BOARD CLEANUP ----------
  window.addEventListener("beforeunload", () => {
    socket.emit("leave_board", { board_id: boardId });
    console.log("👋 Leaving board", boardId);
  });
}
