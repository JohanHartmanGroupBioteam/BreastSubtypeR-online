if (!identical(getOption("BreastSubtypeR.workerAddress"), "127.0.0.1"))
    stop("Start the hosted pilot using its supervised gateway entry point.")
profile <- Sys.getenv("BSR_HOSTED_PROFILE", unset = "")
# An older package or an incomplete deployment must stop before serving its UI.
getFromNamespace(".shiny_hosted_profile", "BreastSubtypeR")(profile, deployment = TRUE)
max_iter <- Sys.getenv("BSR_MAX_ITERATIONS", unset = "100")
if (!identical(max_iter, "100")) stop("The example pilot requires 100 as its iteration ceiling.")
options(BreastSubtypeR.profile = profile,
        BreastSubtypeR.maxIterations = as.integer(max_iter),
        shiny.maxRequestSize = 1, shiny.sanitize.errors = TRUE, shiny.fullstacktrace = FALSE,
        shiny.trace = FALSE, shiny.reactlog = FALSE)
getFromNamespace(".shiny_iteration_limit", "BreastSubtypeR")()
options(sass.cache = file.path(tempdir(), "breastsubtyper-sass"))
shiny::shinyAppDir(
    system.file("ShinyBreastSubtypeR", package = "BreastSubtypeR", mustWork = TRUE)
)
