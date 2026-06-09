$(document).ready(function () {

  var sessionId = sessionStorage.getItem("activeSessionId") || null;
  var userRole = "athlete"; // default tills /api/me svarar
  var deleteTargetId = null;
  var deleteModal = null;

  // ── Välkomstinnehåll per roll ─────────────────────────────────────────────

  var WELCOME = {
    athlete: {
      subtitle: "Din personliga Coachopt AI-assistent",
      description: "Jag hjälper dig följa upp din träning, dagliga rapporter, sömn, kost och mående – allt baserat på din egen data.",
      chips: ["Hur har jag sovit i veckan?", "Vilka träningspass har jag haft i veckan?", "Hur mycket har jag tränat jämfört med gruppen förra månaden?"]
    },
    coach: {
      subtitle: "Coachopt AI-assistent för coacher",
      description: "Jag hjälper dig få en överblick av lagets träning, belastning och välmående. Jämför spelare eller följ upp hela gruppen.",
      chips: ["Visa lagets sömn den senaste månaden", "Hur ser lagets belastning ut den här veckan?", "Jämför spelarnas träning den här veckan"]
    }
  };

  // ── Hjälpfunktioner ───────────────────────────────────────────────────────

  function appendMessage(text, isUser) {
    var card = $('<div class="card mask-custom"><div class="card-body"><div class="mb-0 text-white msg-content"></div></div></div>');
    if (isUser) {
      card.find(".msg-content").text(text);
    } else {
      var parts = text.split(/\n\s*---\s*\n/);
      var summary = parts[0].trim();
      var detail = parts.length > 1 ? parts.slice(1).join("\n\n").trim() : null;

      card.find(".msg-content").html(marked.parse(summary));

      if (detail) {
        var detailEl = $('<div class="msg-detail"></div>').html(marked.parse(detail)).hide();
        var toggleBtn = $('<button class="msg-expand-btn">Visa mer ↓</button>');
        toggleBtn.on("click", function () {
          if (detailEl.is(":visible")) {
            detailEl.hide();
            $(this).text("Visa mer ↓");
          } else {
            detailEl.show();
            $(this).text("Visa mindre ↑");
            $("#chat-window").scrollTop($("#chat-window")[0].scrollHeight);
          }
        });
        card.find(".msg-content").append(toggleBtn).append(detailEl);
      }

      var copyBtn = $('<button class="msg-copy-btn"></button>').html(COPY_ICON + '<span>Kopiera</span>');
      card.find(".card-body").append(copyBtn);
      copyBtn.on("click", function () {
        var rawText = card.find(".msg-content").text();
        navigator.clipboard.writeText(rawText).then(function () {
          copyBtn.html(CHECK_ICON + '<span>Kopierat!</span>').addClass("copied");
          setTimeout(function () {
            copyBtn.html(COPY_ICON + '<span>Kopiera</span>').removeClass("copied");
          }, 2000);
        });
      });
    }
    var li = $('<li class="msg"></li>').addClass(isUser ? "user-msg" : "bot-msg");
    li.append(card);
    $("#chat-window").append(li);
    $("#chat-window").scrollTop($("#chat-window")[0].scrollHeight);
  }

  function clearChat() {
    $("#chat-window").empty();
  }

  function showWelcomeScreen() {
    var w = WELCOME[userRole] || WELCOME.athlete;
    var chipsHtml = w.chips.map(function (c) {
      return '<span class="welcome-chip">' + $('<span>').text(c).html() + '</span>';
    }).join("");
    var html =
      '<li id="welcome-screen">' +
        '<img src="/img/coachopt_logo_white.png" alt="Coachopt" id="welcome-logo" />' +
        '<h2>' + $('<span>').text(w.subtitle).html() + '</h2>' +
        '<p>' + $('<span>').text(w.description).html() + '</p>' +
        '<div class="welcome-chips">' + chipsHtml + '</div>' +
      '</li>';
    $("#chat-window").prepend(html);
  }

  function hideWelcomeScreen() {
    $("#welcome-screen").remove();
  }

  function formatDate(isoString) {
    var d = new Date(isoString);
    var now = new Date();
    var diff = (now - d) / 1000;
    if (diff < 60) return "Just nu";
    if (diff < 3600) return Math.floor(diff / 60) + " min sedan";
    if (diff < 86400) return Math.floor(diff / 3600) + " tim sedan";
    return d.toLocaleDateString("sv-SE");
  }

  // ── Sessionslista ─────────────────────────────────────────────────────────

  var TRASH_ICON = '<svg xmlns="http://www.w3.org/2000/svg" width="13" height="13" fill="currentColor" viewBox="0 0 16 16"><path d="M5.5 5.5A.5.5 0 0 1 6 6v6a.5.5 0 0 1-1 0V6a.5.5 0 0 1 .5-.5zm2.5 0a.5.5 0 0 1 .5.5v6a.5.5 0 0 1-1 0V6a.5.5 0 0 1 .5-.5zm3 .5a.5.5 0 0 0-1 0v6a.5.5 0 0 0 1 0V6z"/><path fill-rule="evenodd" d="M14.5 3a1 1 0 0 1-1 1H13v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V4h-.5a1 1 0 0 1-1-1V2a1 1 0 0 1 1-1H6a1 1 0 0 1 1-1h2a1 1 0 0 1 1 1h3.5a1 1 0 0 1 1 1v1zM4.118 4 4 4.059V13a1 1 0 0 0 1 1h6a1 1 0 0 0 1-1V4.059L11.882 4H4.118zM2.5 3V2h11v1h-11z"/></svg>';
  var COPY_ICON = '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" fill="currentColor" viewBox="0 0 16 16"><path d="M4 1.5H3a2 2 0 0 0-2 2V14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V3.5a2 2 0 0 0-2-2h-1v1h1a1 1 0 0 1 1 1V14a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V3.5a1 1 0 0 1 1-1h1v-1z"/><path d="M9.5 1a.5.5 0 0 1 .5.5v1a.5.5 0 0 1-.5.5h-3a.5.5 0 0 1-.5-.5v-1a.5.5 0 0 1 .5-.5h3zm-3-1A1.5 1.5 0 0 0 5 1.5v1A1.5 1.5 0 0 0 6.5 4h3A1.5 1.5 0 0 0 11 2.5v-1A1.5 1.5 0 0 0 9.5 0h-3z"/></svg>';
  var CHECK_ICON = '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" fill="currentColor" viewBox="0 0 16 16"><path d="M13.854 3.646a.5.5 0 0 1 0 .708l-7 7a.5.5 0 0 1-.708 0l-3.5-3.5a.5.5 0 1 1 .708-.708L6.5 10.293l6.646-6.647a.5.5 0 0 1 .708 0z"/></svg>';

  function loadSessions() {
    $.ajax({
      url: "/api/sessions",
      method: "GET",
      success: function (sessions) {
        var list = $("#session-list");
        list.empty();
        if (sessions.length === 0) {
          list.append('<li class="session-empty">Inga tidigare konversationer</li>');
          return;
        }

        sessions.forEach(function (s) {
          var li = $('<li class="session-item"></li>').attr("data-session-id", s.session_id);
          if (s.session_id === sessionId) li.addClass("active");

          var a = $('<a href="#!"></a>');
          var left = $('<div class="pt-1"></div>');
          left.append($('<p class="fw-bold mb-0 text-white" style="font-size:0.85rem;">Chatt</p>'));
          left.append($('<p class="session-preview mb-0"></p>').text(s.preview));

          var right = $('<div class="pt-1 text-end"></div>');
          right.append($('<p class="session-date mb-0"></p>').text(formatDate(s.created_at)));

          a.append(left).append(right);

          var deleteBtn = $('<button class="session-delete-btn" title="Radera konversation"></button>').html(TRASH_ICON);

          li.append(a).append(deleteBtn);
          list.append(li);
        });
      }
    });
  }

  function loadSessionMessages(sid) {
    $.ajax({
      url: "/api/sessions/" + sid + "/messages",
      method: "GET",
      success: function (messages) {
        clearChat();
        messages.forEach(function (m) {
          appendMessage(m.content, m.role === "user");
        });
      }
    });
  }

  // ── Klick på session ──────────────────────────────────────────────────────

  $("#session-list").on("click", ".session-item", function () {
    var sid = $(this).attr("data-session-id");
    if (sid === sessionId) return;
    sessionId = sid;
    sessionStorage.setItem("activeSessionId", sessionId);
    $(".session-item").removeClass("active");
    $(this).addClass("active");
    loadSessionMessages(sid);
  });

  // ── Radera session ────────────────────────────────────────────────────────

  $("#session-list").on("click", ".session-delete-btn", function (e) {
    e.stopPropagation();
    deleteTargetId = $(this).closest(".session-item").attr("data-session-id");
    deleteModal.show();
  });

  $("#delete-confirm-btn").on("click", function () {
    if (!deleteTargetId) return;
    var sid = deleteTargetId;
    deleteTargetId = null;
    deleteModal.hide();

    $.ajax({
      url: "/api/sessions/" + sid,
      method: "DELETE",
      success: function () {
        if (sid === sessionId) {
          sessionId = null;
          clearChat();
          showWelcomeScreen();
        }
        loadSessions();
      },
      error: function () {
        appendMessage("Kunde inte radera konversationen. Försök igen.", false);
      }
    });
  });

  // ── Ny chatt ──────────────────────────────────────────────────────────────

  $("#new-chat-btn").on("click", function () {
    sessionId = null;
    sessionStorage.removeItem("activeSessionId");
    clearChat();
    showWelcomeScreen();
    $(".session-item").removeClass("active");
  });

  // ── Skicka meddelande ─────────────────────────────────────────────────────

  var isRequestInFlight = false;

  function sendMessage() {
    if (isRequestInFlight) return;
    var userText = $("#user-input").val().trim();
    if (!userText) return;

    hideWelcomeScreen();
    appendMessage(userText, true);
    var input = document.getElementById("user-input");
    input.value = "";
    input.style.height = "";
    isRequestInFlight = true;
    $("#send-btn").prop("disabled", true);

    var typing = $('<li class="typing"><div class="typing-logo-wrap"><img src="/img/coachopt_logo_white.png" alt=""/></div>Tänker...</li>');
    $("#chat-window").append(typing);
    $("#chat-window").scrollTop($("#chat-window")[0].scrollHeight);

    $.ajax({
      url: "/api/chat",
      method: "POST",
      contentType: "application/json",
      data: JSON.stringify({ message: userText, session_id: sessionId }),
      success: function (response) {
        typing.remove();
        if (response.status === "error") {
          appendMessage("Fel: " + response.message, false);
        } else {
          appendMessage(response.message, false);
          if (response.session_id && response.session_id !== sessionId) {
            sessionId = response.session_id;
            sessionStorage.setItem("activeSessionId", sessionId);
            loadSessions();
          }
        }
      },
      error: function () {
        typing.remove();
        appendMessage("Något gick fel. Försök igen.", false);
      },
      complete: function () {
        isRequestInFlight = false;
        $("#send-btn").prop("disabled", false);
        $("#user-input").focus();
      }
    });
  }

  $("#send-btn").on("click", sendMessage);

  $("#user-input").on("keypress", function (e) {
    if (e.which === 13 && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  // ── Välkomstchips ─────────────────────────────────────────────────────────

  $("#chat-window").on("click", ".welcome-chip", function () {
    $("#user-input").val($(this).text());
    sendMessage();
  });

  // ── Textarea auto-resize ──────────────────────────────────────────────────

  $("#user-input").on("input", function () {
    this.style.height = "auto";
    this.style.height = Math.min(this.scrollHeight, 200) + "px";
  });

  // ── Sidopanel toggle ──────────────────────────────────────────────────────

  var ICON_ARROW_LEFT  = '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" fill="currentColor" viewBox="0 0 16 16"><path fill-rule="evenodd" d="M11.354 1.646a.5.5 0 0 1 0 .708L5.707 8l5.647 5.646a.5.5 0 0 1-.708.708l-6-6a.5.5 0 0 1 0-.708l6-6a.5.5 0 0 1 .708 0z"/></svg>';
  var ICON_ARROW_RIGHT = '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" fill="currentColor" viewBox="0 0 16 16"><path fill-rule="evenodd" d="M4.646 1.646a.5.5 0 0 1 .708 0l6 6a.5.5 0 0 1 0 .708l-6 6a.5.5 0 0 1-.708-.708L10.293 8 4.646 2.354a.5.5 0 0 1 0-.708z"/></svg>';

  $("#sidebar-toggle").on("click", function () {
    var collapsed = $("#session-sidebar").toggleClass("collapsed").hasClass("collapsed");
    $(this).html(collapsed ? ICON_ARROW_RIGHT : ICON_ARROW_LEFT)
           .attr("title", collapsed ? "Visa meny" : "Dölj meny");
  });

  // ── Dark mode ─────────────────────────────────────────────────────────────

  var ICON_MOON = '<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" fill="currentColor" viewBox="0 0 16 16"><path d="M6 .278a.768.768 0 0 1 .08.858 7.208 7.208 0 0 0-.878 3.46c0 4.021 3.278 7.277 7.318 7.277.527 0 1.04-.055 1.533-.16a.787.787 0 0 1 .81.316.733.733 0 0 1-.031.893A8.349 8.349 0 0 1 8.344 16C3.734 16 0 12.286 0 7.71 0 4.266 2.114 1.312 5.124.06A.752.752 0 0 1 6 .278z"/></svg>';
  var ICON_SUN = '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" fill="currentColor" viewBox="0 0 16 16"><path d="M8 11a3 3 0 1 1 0-6 3 3 0 0 1 0 6zm0 1a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM8 0a.5.5 0 0 1 .5.5v2a.5.5 0 0 1-1 0v-2A.5.5 0 0 1 8 0zm0 13a.5.5 0 0 1 .5.5v2a.5.5 0 0 1-1 0v-2A.5.5 0 0 1 8 13zm8-5a.5.5 0 0 1-.5.5h-2a.5.5 0 0 1 0-1h2a.5.5 0 0 1 .5.5zM3 8a.5.5 0 0 1-.5.5h-2a.5.5 0 0 1 0-1h2A.5.5 0 0 1 3 8zm10.657-5.657a.5.5 0 0 1 0 .707l-1.414 1.415a.5.5 0 1 1-.707-.707l1.414-1.414a.5.5 0 0 1 .707 0zm-9.193 9.193a.5.5 0 0 1 0 .707L3.05 13.657a.5.5 0 0 1-.707-.707l1.414-1.414a.5.5 0 0 1 .707 0zm9.193 2.121a.5.5 0 0 1-.707 0l-1.414-1.414a.5.5 0 0 1 .707-.707l1.414 1.414a.5.5 0 0 1 0 .707zM4.464 4.465a.5.5 0 0 1-.707 0L2.343 3.05a.5.5 0 1 1 .707-.707l1.414 1.414a.5.5 0 0 1 0 .707z"/></svg>';

  function applyDarkMode(on) {
    if (on) {
      $("body").addClass("dark-mode");
      $("#dark-mode-toggle").html(ICON_SUN + '<span class="dark-mode-label">Ljust läge</span>');
    } else {
      $("body").removeClass("dark-mode");
      $("#dark-mode-toggle").html(ICON_MOON + '<span class="dark-mode-label">Mörkt läge</span>');
    }
  }

  applyDarkMode(localStorage.getItem("darkMode") === "true");

  $("#dark-mode-toggle").on("click", function () {
    var isDark = !$("body").hasClass("dark-mode");
    applyDarkMode(isDark);
    localStorage.setItem("darkMode", isDark ? "true" : "false");
  });

  // ── Informationspanel ────────────────────────────────────────────────────

  var infoPanelOpen = localStorage.getItem("infoPanelOpen") !== "false";
  if (infoPanelOpen) $("body").addClass("info-open");
  else $("#info-panel").addClass("collapsed");

  $("#info-panel-close").on("click", function () {
    $("body").removeClass("info-open");
    $("#info-panel").addClass("collapsed");
    localStorage.setItem("infoPanelOpen", "false");
  });

  $("#info-reopen-btn").on("click", function () {
    $("body").addClass("info-open");
    $("#info-panel").removeClass("collapsed");
    localStorage.setItem("infoPanelOpen", "true");
  });

  $(".info-section-toggle").on("click", function () {
    $(this).closest(".info-section").toggleClass("open");
  });

  // ── Initialisera ──────────────────────────────────────────────────────────

  deleteModal = new bootstrap.Modal(document.getElementById("delete-modal"));

  $.ajax({
    url: "/api/me",
    method: "GET",
    success: function (data) {
      userRole = data.role;
      hideWelcomeScreen();
      showWelcomeScreen();
    }
  });

  loadSessions();

});
