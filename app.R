options(sass.cache = file.path(tempdir(), "breastsubtyper-sass"))
shiny::shinyAppDir(
    system.file("ShinyBreastSubtypeR", package = "BreastSubtypeR", mustWork = TRUE)
)
