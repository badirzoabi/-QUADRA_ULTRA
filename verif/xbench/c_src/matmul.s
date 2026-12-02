	.file	"matmul.c"
	.option nopic
	.attribute arch, "rv32i2p1_m2p0"
	.attribute unaligned_access, 0
	.attribute stack_align, 16
	.text
	.align	2
	.globl	matmul
	.type	matmul, @function
matmul:
	ble	a0,zero,.L9
	addi	sp,sp,-16
	sw	s0,12(sp)
	mv	t5,a0
	mv	t2,a2
	mv	t6,a3
	slli	a0,a0,2
	mv	t4,a1
	add	a6,a1,a0
	li	t0,0
	li	s0,0
	j	.L3
.L5:
	addi	a5,t0,1
	add	t4,t4,a0
	add	a6,a6,a0
	add	t6,t6,a0
	beq	t0,t3,.L1
	mv	t0,a5
.L3:
	mv	t1,t2
	mv	a7,t6
	mv	t3,s0
.L6:
	mv	a3,t1
	mv	a5,t4
	li	a2,0
.L4:
	lw	a4,0(a5)
	lw	a1,0(a3)
	mul	a4,a4,a1
	add	a2,a2,a4
	addi	a5,a5,4
	add	a3,a3,a0
	bne	a5,a6,.L4
	sw	a2,0(a7)
	addi	a5,t3,1
	addi	a7,a7,4
	addi	t1,t1,4
	beq	t5,a5,.L5
	mv	t3,a5
	j	.L6
.L1:
	lw	s0,12(sp)
	addi	sp,sp,16
	jr	ra
.L9:
	ret
	.size	matmul, .-matmul
	.ident	"GCC: (13.2.0-11ubuntu1+12) 13.2.0"
