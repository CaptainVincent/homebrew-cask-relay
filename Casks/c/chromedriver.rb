cask "chromedriver" do
  arch arm: "arm64", intel: "x64"

  version "159.0.8154.112"
  sha256 arm:   "6f062480a6263d08979307e794abdc329db52bed031a4813d708dc12c46a4730",
         intel: "a5e7b2b5ed907cffa6f0526fd6b5a242f9b81be1e844794e41e6d548676a5f48"

  url "https://storage.googleapis.com/chrome-for-testing-public/#{version}/mac-#{arch}/chromedriver-mac-#{arch}.zip"
  name "ChromeDriver"
  desc "Automated testing of webapps for Google Chrome"
  homepage "https://chromedriver.chromium.org/"

  livecheck do
    url "https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions.json"
    strategy :json do |json|
      json.dig("channels", "Stable", "version")
    end
  end


  conflicts_with cask: "chromedriver@beta"
  depends_on :macos

  binary "chromedriver-mac-#{arch}/chromedriver"

  zap :not_required
end
