// Sidebar tabs shown on every signed-in page
const WORKSPACE_TABS = [
  { id: "home", href: "home.html", icon: "icon-home", label: "Home" },
  { id: "dashboard", href: "dashboard.html", icon: "icon-chart", label: "Dashboard" },
  { id: "new-assessment", href: "new-assessment.html", icon: "icon-upload", label: "New assessment" },
  { id: "assessment-history", href: "assessment-history.html", icon: "icon-history", label: "Assessment history" },
  { id: "ai-suggestions", href: "ai-suggestions.html", icon: "icon-chat", label: "AI Suggestions" },
  { id: "legal-consultation", href: "legal-consultation.html", icon: "icon-scale", label: "Legal Consultation" }
];

// Bottom links in the sidebar
const WORKSPACE_BOTTOM_LINKS = [
  { id: "profile-settings", href: "profile-settings.html", icon: "icon-gear", label: "Profile & Settings" },
  { id: "contact", href: "contact.html", icon: "icon-help", label: "Help & support" }
];

const DRISHTI_LOGO_SRC = "assets/drishti_logo.png";
const DRISHTI_LOGO_ALT = "DRISHTI – Digital Regulatory Intelligence System for Holistic Insights";

function _escLayout(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function buildLogoLink(href) {
  return (
    '<a href="' + href + '" class="logo">' +
      '<img src="' + DRISHTI_LOGO_SRC + '" alt="' + DRISHTI_LOGO_ALT + '" class="logo-img">' +
    "</a>"
  );
}

// Build navigation links HTML from a tab list
function buildNavLinks(tabs, activePage) {
  let html = "";
  for (let i = 0; i < tabs.length; i++) {
    const tab = tabs[i];
    const activeClass = tab.id === activePage ? ' class="active"' : "";
    html += '<a href="' + tab.href + '"' + activeClass + '>';
    html += '<span class="icon ' + tab.icon + '"></span>' + tab.label;
    html += "</a>";
  }
  return html;
}

// Fill sidebar and topbar for signed-in workspace pages
function loadWorkspaceLayout() {
  const activePage = document.body.getAttribute("data-page") || "";
  const crumb = document.body.getAttribute("data-crumb") || "Workspace";
  const workspaceName = getUserItem("organisation") || "Your Workspace";
  const userName = getUserItem("full_name") || "Account";

  const sidebar = document.getElementById("app-sidebar");
  if (sidebar) {
    sidebar.innerHTML =
      buildLogoLink("index.html") +
      '<div class="workspace">Workspace<strong>' + _escLayout(workspaceName) + "</strong></div>" +
      '<nav class="nav">' + buildNavLinks(WORKSPACE_TABS, activePage) + "</nav>" +
      '<div class="sidebar-bottom">' +
        buildNavLinks(WORKSPACE_BOTTOM_LINKS, activePage) +
        '<a href="#" id="workspace-logout-link"><span class="icon icon-gear"></span>Sign out</a>' +
        '<div class="private-note"><strong>Private by design</strong>Your documents stay within your workspace.</div>' +
      "</div>";

    const logoutLink = document.getElementById("workspace-logout-link");
    if (logoutLink) {
      logoutLink.addEventListener("click", function (event) {
        event.preventDefault();
        clearUserSession();
        window.location.href = "index.html";
      });
    }
  }

  const topbar = document.getElementById("app-topbar");
  if (topbar) {
    topbar.innerHTML =
      '<div class="crumbs">Workspace / <span>' + _escLayout(crumb) + "</span></div>" +
      '<div class="topbar-right">' +
        '<form class="topbar-search" id="topbar-search-form">' +
          '<span class="icon icon-search"></span>' +
          '<input type="text" name="q" placeholder="Search workspace">' +
        "</form>" +
        '<a href="contact.html">Support</a>' +
        '<a href="profile-settings.html" class="user">' + _escLayout(userName) + " &#9662;</a>" +
      "</div>";

    const searchForm = document.getElementById("topbar-search-form");
    if (searchForm) {
      searchForm.addEventListener("submit", function (event) {
        event.preventDefault();
        const q = searchForm.querySelector('input[name="q"]').value.trim();
        if (q) {
          window.location.href = "assessment-history.html?q=" + encodeURIComponent(q);
        } else {
          window.location.href = "assessment-history.html";
        }
      });
    }
  }
}

// Shared footer used on every page (same as the signup/home page footer)
function loadSiteFooter() {
  const footer = document.getElementById("site-footer");
  if (!footer) return;
  footer.innerHTML =
    "<p>&copy; 2026 DRISHTI &middot; Designed for responsible assessment</p>" +
    "<div>" +
      '<a href="terms-privacy.html">Terms &amp; Privacy</a>' +
      '<a href="contact.html">Contact support</a>' +
    "</div>";
}

// Fill header and footer for public pages
function loadPublicLayout() {
  const header = document.getElementById("site-header");
  if (header) {
    header.innerHTML =
      buildLogoLink("index.html") +
      '<nav class="site-nav">' +
        '<a href="index.html">Home</a>' +
        '<a href="about.html">About</a>' +
        '<a href="contact.html">Contact</a>' +
        '<a href="index.html" class="btn">Log in</a>' +
        '<a href="new-assessment.html" class="btn btn-primary">Start an assessment</a>' +
      "</nav>";
  }

  loadSiteFooter();
}
