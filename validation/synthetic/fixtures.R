# Run with the isolated baseline library first on .libPaths().
w <- Sys.getenv("BSR_WORK")
o <- Sys.getenv("BSR_OUT")
stopifnot(as.character(packageVersion("BreastSubtypeR")) == "1.7.0")
library(data.table)
setDTthreads(1L)
RNGkind("Mersenne-Twister","Inversion","Rejection")
e <- new.env()
utils::data("OSLO2EMIT0obj", package="BreastSubtypeR", envir=e)
model <- as.data.frame(SummarizedExperiment::rowData(e$OSLO2EMIT0obj$se_obj))
stopifnot(nrow(model)==569L, !anyDuplicated(model$ENTREZID))
manifest <- list()
for (raw in c(FALSE,TRUE)) {
    nr <- 5350L
    nc <- 100L
    id <- paste0(if(raw)"raw" else "norm","_",nr,"x",nc)
    seed <- 260210L+as.integer(raw)
    set.seed(seed)
    target <- file.path(w,"fixtures",id)
    dir.create(target,showWarnings=FALSE)
    ids <- sprintf("%s_S%03d",id,seq_len(nc))
    probes <- sprintf("SYN%07d",seq_len(nr))
    h <- nr-nrow(model)
    ann <- data.frame(probe=probes,SYMBOL=c(as.character(model$SYMBOL),paste0("SyntheticGene",seq_len(h))),
        ENTREZID=c(as.character(model$ENTREZID),as.character(90000000L+seq_len(h))))
    if(raw) ann$Length <- sample(300:6500,nr,replace=TRUE)
    ph <- data.frame(PatientID=ids, ER=rep(c("ER+","ER-"),length.out=nc),
        HER2=rep(c("HER2+","HER2+","HER2-","HER2-"),length.out=nc),
        PR=rep(c("PR+","PR-"),length.out=nc),TSIZE=rep(0:1,length.out=nc),
        NODE=rep(c(0L,1L,2L,4L,5L),length.out=nc))
    gene <- rnorm(nr,6,1.4)
    response <- rnorm(nr,0,.65)
    mat <- vapply(seq_len(nc),function(j) {
        x <- gene + response * (ph$ER[j]=="ER+") + rnorm(1,0,.2)
        if(raw) as.double(rnbinom(nr,size=8,mu=2^x)) else round(x+rnorm(nr,0,.65),7)
    },numeric(nr))
    colnames(mat) <- ids
    inputs <- list(GEX=data.table(probe=probes,as.data.table(mat)),anno=ann,clinic=ph)
    for (key in names(inputs)) {
        f <- file.path(target,paste0(key,".txt"))
        fwrite(inputs[[key]],f,sep="\t",quote=FALSE,eol="\n",nThread=1L)
        manifest[[length(manifest)+1L]] <- data.frame(fixture=id,regime=if(raw)"raw" else "normalized_log2",
            features=nr,samples=nc,seed=seed,input=key,bytes=file.size(f),sha256=digest::digest(file=f,algo="sha256"),
            model_ids=569L,missing_values=0L,eligibility="Mixed ER/HER2; all four receptor strata >= 24; verify actual AUTO dispatch")
    }
}
fwrite(rbindlist(manifest),file.path(o,"FIXTURE_MANIFEST.tsv"),sep="\t",quote=FALSE)
