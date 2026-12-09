// The only sign-in is Continue with Google (auth/google_signin.py); the
// callback comes back here with ?error= when it didn't work.
(function () {
  var messages = {
    failed: "That didn't work - please try again.",
    full: "Wi is full right now - check back soon."
  };
  var error = new URLSearchParams(window.location.search).get('error');
  if (error) {
    var box = document.getElementById('signinError');
    box.textContent = messages[error] || messages.failed;
    box.style.display = 'block';
  }
})();
