spec <- "/opt/bsr/spec"
lock <- read.delim(file.path(spec, "sources.tsv"), colClasses = "character")
pin <- read.delim(file.path(spec, "package.tsv"), colClasses = "character")
stopifnot(as.character(getRversion()) == "4.6.2", Sys.info()[["machine"]] == "x86_64")
library_path <- normalizePath(Sys.getenv("R_LIBS"), mustWork = TRUE)
packages <- c(lock$package, pin$package)
stopifnot(!anyDuplicated(packages))
for (i in seq_along(packages)) {
    package <- packages[[i]]
    expected <- c(lock$version, pin$version)[[i]]
    stopifnot(dirname(normalizePath(find.package(package))) == library_path,
              packageDescription(package, fields = "Version") == expected,
              requireNamespace(package, quietly = TRUE))
}

db <- installed.packages()
roots <- c("BreastSubtypeR", "shiny", "bslib", "htmltools", "S4Vectors", "BiocVersion")
closure <- unique(unlist(tools::package_dependencies(
    roots, db = db, which = c("Depends", "Imports", "LinkingTo"), recursive = TRUE
)))
base <- rownames(db)[which(db[, "Priority"] == "base")]
stopifnot(all(c(roots, closure) %in% c(packages, base)),
          packageDescription("BiocVersion", fields = "Version") == "3.24.0",
          capabilities("png"), capabilities("cairo"))
app <- system.file("ShinyBreastSubtypeR", package = "BreastSubtypeR", mustWork = TRUE)
if (nzchar(system.file("HOSTED-ONLY", package = "BreastSubtypeR")))
    options(BreastSubtypeR.profile="example-only", BreastSubtypeR.workerAddress="127.0.0.1")
stopifnot(all(file.exists(file.path(app, c("ui.R", "server.R", "logo.svg")))),
          inherits(shiny::shinyAppDir(app), "shiny.appobj"))
cat("Verified", length(packages), "locked packages on", R.version.string, "\n")
