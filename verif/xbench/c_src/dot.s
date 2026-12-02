	.file	"dot.c"
	.option nopic
	.attribute arch, "rv32i2p1_m2p0"
	.attribute unaligned_access, 0
	.attribute stack_align, 16
	.text
	.align	2
	.globl	dot
	.type	dot, @function
dot:
	ble	a0,zero,.L4
	mv	a5,a1
	slli	a0,a0,2
	add	a1,a1,a0
	li	a0,0
.L3:
	lw	a4,0(a5)
	lw	a3,0(a2)
	mul	a4,a4,a3
	add	a0,a0,a4
	addi	a5,a5,4
	addi	a2,a2,4
	bne	a5,a1,.L3
	ret
.L4:
	li	a0,0
	ret
	.size	dot, .-dot
	.ident	"GCC: (13.2.0-11ubuntu1+12) 13.2.0"
