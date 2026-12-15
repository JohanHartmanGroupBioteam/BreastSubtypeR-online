# Only this worker opens the hosted wrapper. The external listener belongs to Caddy.
run_pilot_worker <- function(directory) {
    address <- "127.0.0.1"
    options(BreastSubtypeR.workerAddress = address)
    shiny::runApp(directory, host = address, port = 3839L, launch.browser = FALSE)
}
