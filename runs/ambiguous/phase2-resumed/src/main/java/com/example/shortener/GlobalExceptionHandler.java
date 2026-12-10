package com.example.shortener;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

@RestControllerAdvice
public class GlobalExceptionHandler {

 @ExceptionHandler({InvalidLinkException.class, HttpMessageNotReadableException.class})
 public ResponseEntity<ErrorResponse> badRequest(Exception e) {
 String msg = e instanceof InvalidLinkException ? e.getMessage() : "Malformed request";
 return ResponseEntity.status(HttpStatus.BAD_REQUEST)
 .body(new ErrorResponse(400, msg));
 }

 @ExceptionHandler(LinkNotFoundException.class)
 public ResponseEntity<ErrorResponse> notFound(LinkNotFoundException e) {
 return ResponseEntity.status(HttpStatus.NOT_FOUND)
 .body(new ErrorResponse(404, e.getMessage()));
 }
}
